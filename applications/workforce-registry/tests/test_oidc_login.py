"""Changed-point OIDC contract tests; no DiOS process, model or customer data."""
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from authlib.integrations.starlette_client import OAuth
from joserfc import jwt
from joserfc.jwk import RSAKey

from dios_workforce.service import create_app
from dios_workforce.oidc import SessionStore, OIDCLogin
from dios_workforce.registry import RegistryError


class OIDCLoginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        secret = self.root / 'client.secret'
        secret.write_text('test-client-secret');secret.chmod(0o600)
        self.issuer = 'https://idp.example.test'
        self.origin = 'https://non1.example.test'
        self.key = RSAKey.generate_key(parameters={'kid': 'test-key'})
        self.nonce = '';self.challenge = '';self.state = ''
        self.claims = {};self.subject = 'stable-user-1';self.disabled = False;self.unavailable = False
        self.bad_metadata = False;self.wrong_userinfo = False;self.tokens = 0;self.wrong_key = False
        self.config = dict(state_dir=str(self.root/'state'), accounts={}, templates={},
            operators=[dict(id='mapped-admin', role='admin', oidc_subject=self.subject)],
            oidc=dict(issuer=self.issuer, public_url=self.origin, client_id='non1', client_secret_file=str(secret)))
        original = OAuth.register
        def register(oauth, *args, **kwargs):
            kwargs['client_kwargs']['transport'] = httpx.MockTransport(self.provider)
            return original(oauth, *args, **kwargs)
        self.registration = patch.object(OAuth, 'register', register)
        self.registration.start()
        self.app = create_app(self.config)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=self.origin)

    async def asyncTearDown(self):
        await self.client.aclose()
        self.registration.stop();self.temp.cleanup()

    def provider(self, request):
        path = request.url.path
        if self.unavailable:
            raise httpx.ConnectError('offline', request=request)
        if path.endswith('/.well-known/openid-configuration'):
            return httpx.Response(200, json=dict(issuer='https://wrong.test' if self.bad_metadata else self.issuer,
                authorization_endpoint=self.issuer+'/authorize', token_endpoint=self.issuer+'/token',
                userinfo_endpoint=self.issuer+'/userinfo', jwks_uri=self.issuer+'/jwks',
                id_token_signing_alg_values_supported=['RS256'], code_challenge_methods_supported=['S256']))
        if path == '/jwks':
            return httpx.Response(200, json={'keys':[self.key.as_dict(private=False)]})
        if path == '/token':
            self.tokens += 1
            body = parse_qs(request.content.decode())
            verifier = body['code_verifier'][0]
            actual = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
            self.assertEqual(actual, self.challenge)
            self.assertEqual(body['redirect_uri'][0], self.origin+'/api/v1/auth/callback')
            self.assertTrue(request.headers['authorization'].startswith('Basic '))
            claims = dict(iss=self.issuer, sub=self.subject, aud='non1', iat=int(time.time()),
                          exp=int(time.time())+300, nonce=self.nonce)
            claims.update(self.claims)
            key = RSAKey.generate_key() if self.wrong_key else self.key
            token = jwt.encode({'alg':'RS256', 'kid':'test-key'}, claims, key)
            return httpx.Response(200, json=dict(access_token='upstream-secret', token_type='Bearer', expires_in=300, id_token=token))
        if path == '/userinfo':
            if self.disabled:
                return httpx.Response(401, json={'error':'invalid_token'})
            self.assertEqual(request.headers['authorization'], 'Bearer upstream-secret')
            return httpx.Response(200, json={'sub':'different' if self.wrong_userinfo else self.subject})
        raise AssertionError(path)

    async def start(self, next='/organization'):
        response = await self.client.get('/api/v1/auth/login', params={'next':next})
        self.assertEqual(response.status_code, 302, response.text)
        query = parse_qs(urlsplit(response.headers['location']).query)
        self.nonce = query['nonce'][0];self.challenge = query['code_challenge'][0];self.state = query['state'][0]
        self.assertEqual(query['code_challenge_method'], ['S256'])
        return response

    async def callback(self, **params):
        return await self.client.get('/api/v1/auth/callback', params=dict(code='valid-code', state=self.state, **params))

    async def login(self):
        await self.start()
        response = await self.callback()
        self.assertEqual(response.headers['location'], '/organization')
        return response

    async def test_login_cookie_permissions_csrf_logout_and_replay(self):
        response = await self.login()
        cookie = response.headers.get_list('set-cookie')[0]
        self.assertIn('HttpOnly', cookie);self.assertIn('Secure', cookie);self.assertIn('SameSite=lax', cookie)
        self.assertNotIn('upstream-secret', cookie)
        session = (await self.client.get('/api/v1/auth/session')).json()
        self.assertEqual(session['actor'], 'mapped-admin')
        self.assertNotIn('upstream-secret', json.dumps(session))
        self.assertEqual((await self.client.get('/api/v1/state')).status_code, 200)
        value = dict(name='Enterprise', expected_version=0)
        self.assertEqual((await self.client.put('/api/v1/organization', json=value)).status_code, 403)
        headers = {'Origin':self.origin, 'X-CSRF-Token':session['csrf_token']}
        self.assertEqual((await self.client.put('/api/v1/organization', json=value, headers=headers)).status_code, 200)
        self.assertEqual((await self.callback()).headers['location'], '/?login_error=LOGIN_FAILED')
        self.assertEqual(self.tokens, 1)
        sid = self.client.cookies.get('non1_session')
        self.unavailable = True
        self.assertEqual((await self.client.post('/api/v1/auth/logout', json={}, headers=headers)).status_code, 200)
        self.client.cookies.set('non1_session', sid)
        self.assertEqual((await self.client.get('/api/v1/state')).status_code, 401)

    async def test_state_is_bound_to_browser_and_single_use(self):
        await self.start()
        name = next(key for key in self.client.cookies if key.startswith('non1_login_'))
        cookie = self.client.cookies.get(name)
        self.client.cookies.clear()
        self.assertIn('LOGIN_FAILED', (await self.callback()).headers['location'])
        self.assertEqual(self.tokens, 0)

        await self.start()
        response = await self.client.get('/api/v1/auth/callback', params={'state':self.state})
        self.assertIn('LOGIN_FAILED', response.headers['location'])
        self.assertEqual(self.tokens, 0)
        self.client.cookies.set(name, cookie)
        self.state = 'tampered'
        self.assertIn('LOGIN_FAILED', (await self.callback()).headers['location'])
        self.assertEqual(self.tokens, 0)

    async def test_tabs_have_independent_state_pkce_and_return_paths(self):
        tabs = []
        for path in ('/work', '/employees'):
            await self.start(path)
            tabs.append((path, self.nonce, self.challenge, self.state))
        for path, self.nonce, self.challenge, self.state in tabs:
            self.assertEqual((await self.callback()).headers['location'], path)
            self.assertIn('LOGIN_FAILED', (await self.callback()).headers['location'])
        self.assertEqual(self.tokens, 2)
        self.assertFalse(any(k.startswith('non1_login_') for k in self.client.cookies))

    async def test_expired_form_restarts_once_with_new_proofs(self):
        await self.start('/work')
        old = self.nonce, self.challenge, self.state
        params = dict(state=self.state, error='login_required')
        response = await self.client.get('/api/v1/auth/callback', params=params)
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response.headers['location']).query)
        self.nonce, self.challenge, self.state = [query[k][0] for k in ('nonce','code_challenge','state')]
        for before, after in zip(old, (self.nonce, self.challenge, self.state)):
            self.assertNotEqual(before, after)
        replay = await self.client.get('/api/v1/auth/callback', params=params)
        self.assertEqual(replay.headers['location'], '/')
        self.assertEqual(replay.status_code, 303)
        self.assertEqual(self.tokens, 0)
        self.assertEqual((await self.callback()).headers['location'], '/work')

    async def test_restart_requires_matching_issuer_and_preserves_prompt(self):
        for issuer in ('https://wrong.test', self.issuer):
            request = await self.client.get('/api/v1/auth/login', params={'prompt':'login'})
            state = parse_qs(urlsplit(request.headers['location']).query)['state'][0]
            response = await self.client.get('/api/v1/auth/callback',
                params=dict(state=state, error='login_required', iss=issuer))
            if issuer != self.issuer:
                self.assertIn('LOGIN_FAILED', response.headers['location'])
            else:
                query = parse_qs(urlsplit(response.headers['location']).query)
                self.assertEqual(query['prompt'], ['login'])
        self.assertEqual(self.tokens, 0)

    async def test_expired_code_never_exchanged_and_no_restart_loop(self):
        await self.start()
        store = SessionStore(self.root/'state'/'auth')
        with store.connect() as db:
            db.execute("UPDATE sessions SET expires=0 WHERE kind='login'")
        response = await self.callback()
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response.headers['location']).query)
        retry = await self.client.get('/api/v1/auth/callback',
            params=dict(state=query['state'][0], error='login_required'))
        self.assertIn('LOGIN_FAILED', retry.headers['location'])
        self.assertEqual(self.tokens, 0)

    async def test_logout_cancels_all_pending_tabs(self):
        states = []
        for _ in range(2):
            await self.start()
            states.append(self.state)
        cookies = dict(self.client.cookies)
        response = await self.client.post('/api/v1/auth/logout', json={}, headers={'Origin':self.origin})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.client.cookies)
        self.client.cookies.update(cookies)
        for self.state in states:
            self.assertIn('LOGIN_FAILED', (await self.callback()).headers['location'])
        self.assertEqual(self.tokens, 0)

    async def test_claim_validation_and_signature_reject(self):
        for claims in ({'iss':'https://evil.test'}, {'aud':'another-app'}, {'nonce':'wrong'}, {'nonce':'wrong','nonce_supported':False}, {'exp':1}, {'sub':None}):
            with self.subTest(claims=claims):
                self.claims = claims
                await self.start()
                self.assertIn('LOGIN_FAILED', (await self.callback()).headers['location'])
                self.assertIsNone(self.client.cookies.get('non1_session'))
        self.claims = {};self.wrong_key = True
        await self.start()
        self.assertIn('LOGIN_FAILED', (await self.callback()).headers['location'])

    async def test_unknown_subject_not_username_mapping(self):
        self.subject = 'unmapped'
        await self.start()
        self.assertIn('ACCOUNT_NOT_AUTHORIZED', (await self.callback()).headers['location'])
        self.assertIsNone(self.client.cookies.get('non1_session'))

    async def test_explicit_private_development_origin(self):
        self.config['oidc'].update(issuer='http://172.26.169.42:18286', allow_loopback_http=True)
        with self.assertRaises(RegistryError):
            OIDCLogin(self.config)
        self.config['oidc']['development_http_origins'] = ['http://172.26.169.42:18286']
        client = OIDCLogin(self.config)
        client.validate_url('http://172.26.169.42:18286/userinfo')
        for url in ('http://172.26.169.42:18287/userinfo', 'http://172.26.169.43:18286/userinfo',
                    'http://evil.example/userinfo', 'http://user@172.26.169.42:18286/userinfo'):
            with self.subTest(url=url), self.assertRaises(RegistryError):client.validate_url(url)
        self.config['oidc']['allow_loopback_http'] = False
        with self.assertRaises(RegistryError):OIDCLogin(self.config)
        self.config['oidc']['allow_loopback_http'] = True
        self.config['oidc']['development_http_origins'] = ['http://8.8.8.8']
        with self.assertRaises(RegistryError):OIDCLogin(self.config)

    async def test_standard_reauthentication_prompt(self):
        await self.login()
        response = await self.client.get('/api/v1/auth/login', params={'prompt':'login','next':'/employees'})
        query = parse_qs(urlsplit(response.headers['location']).query)
        self.assertEqual(query['prompt'], ['login'])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertEqual((await self.client.get('/api/v1/state')).status_code, 401)
        ordinary = await self.client.get('/api/v1/auth/login')
        self.assertNotIn('prompt', parse_qs(urlsplit(ordinary.headers['location']).query))

    async def test_revocation_outage_and_userinfo_subject_mismatch(self):
        await self.login()
        self.unavailable = True
        self.assertEqual((await self.client.get('/api/v1/state')).status_code, 503)
        self.unavailable = False
        self.assertEqual((await self.client.get('/api/v1/state')).status_code, 200)
        self.disabled = True
        self.assertEqual((await self.client.get('/api/v1/state')).status_code, 401)
        self.disabled = False
        await self.login()
        self.wrong_userinfo = True
        self.assertEqual((await self.client.get('/api/v1/state')).status_code, 401)

    async def test_restart_expiry_and_local_operator_disable(self):
        await self.login()
        restarted = create_app(self.config)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=restarted), base_url=self.origin, cookies=self.client.cookies) as browser:
            self.assertEqual((await browser.get('/api/v1/state')).status_code, 200)
            self.config['operators'][0]['enabled'] = False
            self.assertEqual((await browser.get('/api/v1/state')).status_code, 401)
            self.config['operators'][0]['enabled'] = True
            store = SessionStore(self.root/'state'/'auth')
            with store.connect() as db:
                db.execute('UPDATE sessions SET expires=0 WHERE kind=?', ('session',))
            self.assertEqual((await browser.get('/api/v1/state')).status_code, 401)

    async def test_reader_and_department_scope_unchanged(self):
        self.config['operators'][0].update(role='reader', department_ids=['allowed-dept'])
        await self.login()
        state = (await self.client.get('/api/v1/state')).json()
        self.assertEqual(state['role'], 'reader')
        self.assertEqual(state['access']['department_ids'], ['allowed-dept'])
        session = (await self.client.get('/api/v1/auth/session')).json()
        response = await self.client.put('/api/v1/organization', json={'name':'Forbidden','expected_version':0},
            headers={'Origin':self.origin, 'X-CSRF-Token':session['csrf_token']})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['error'], 'ADMIN_REQUIRED')

    async def test_metadata_issuer_redirect_and_legacy_token(self):
        self.bad_metadata = True
        self.assertEqual((await self.client.get('/api/v1/auth/login')).status_code, 503)
        self.bad_metadata = False
        self.app = create_app(self.config)
        await self.client.aclose()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=self.origin)
        await self.start('https://evil.test')
        self.assertEqual((await self.callback()).headers['location'], '/')
        # An invalid explicit Bearer header must not fall back to a valid cookie.
        self.assertEqual((await self.client.get('/api/v1/state', headers={'Authorization':'Bearer wrong'})).status_code, 401)
        token = self.root/'operator.token';token.write_text('legacy-'+'x'*32);token.chmod(0o600)
        self.config.pop('oidc');self.config['operators'][0]['token_file'] = str(token)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config)), base_url=self.origin) as client:
            self.assertFalse((await client.get('/api/v1/auth/session')).json()['enabled'])
            self.assertEqual((await client.get('/api/v1/state', headers={'Authorization':'Bearer '+token.read_text()})).status_code, 200)


if __name__ == '__main__':
    unittest.main()
