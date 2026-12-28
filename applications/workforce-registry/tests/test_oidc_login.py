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

    async def test_return_to_work_desk_only(self):
        desk = '/api/v1/work-items/a_1-b/desk'
        for target in (desk, desk + '/approvals', desk + '/../semantics', desk + '/approvals?next=/'):
            await self.start(target)
            response = await self.callback()
            self.assertEqual(response.headers['location'], target if target in (desk, desk + '/approvals') else '/')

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

    async def test_grant_audit_uses_authenticated_subject(self):
        from types import SimpleNamespace
        from fastapi import HTTPException
        from dios_workforce.authorization import Authorization, scim_group_id
        from dios_workforce.directory import Directory
        from dios_workforce.external_access import prepare_grant_set
        from dios_workforce.organization import Organization
        from dios_workforce.registry import Registry

        await self.login()
        session = (await self.client.get('/api/v1/auth/session')).json()
        headers = {'origin': self.origin, 'x-csrf-token': session['csrf_token'], 'actor': 'untrusted'}
        request = SimpleNamespace(method='PUT', cookies=self.client.cookies, headers=headers)
        registry = Registry(self.root/'state')
        self.addCleanup(registry.close)
        organization = Organization(registry)
        Directory(organization)
        auth = Authorization(organization)
        with registry.db:
            registry.db.execute('INSERT INTO non1_directory_resources VALUES (?,?,?,?)',
                                ('hr', 'groups', 'g/1', json.dumps(dict(name='group', members=[]))))
        group = scim_group_id('hr', 'g/1')
        auth.grant(group, dict(expected_version=0, grants=[dict(role='organization_admin', department_ids=[])]),
                   session['actor'])
        login = OIDCLogin(self.config)
        async def prepare(actor):
            return await prepare_grant_set(auth, login, request, actor=actor, group_id=group,
                                           source='hr', resource='g/1', version=7)
        payload = await prepare(session['actor'])
        self.assertEqual(payload['operatorSubject'], self.subject)
        self.assertEqual(payload['subject'], 'g/1')
        self.assertEqual(payload['expectedVersion'], 7)
        self.assertEqual(payload['items'], [dict(role='organization_admin', scope=dict(type='*', id='*'))])
        with self.assertRaisesRegex(RegistryError, 'OIDC_ACTOR_MISMATCH'):
            await prepare('untrusted')
        headers['authorization'] = 'Bearer untrusted'
        with self.assertRaisesRegex(RegistryError, 'OIDC_SESSION_REQUIRED'):
            await prepare(session['actor'])
        del headers['authorization'], headers['x-csrf-token']
        with self.assertRaises(HTTPException) as denied:
            await prepare(session['actor'])
        self.assertEqual(denied.exception.status_code, 403)

    async def external_app(self, *, base_url='https://access.example.test', token='fixture-query'):
        from dios_workforce.authorization import Authorization
        from dios_workforce.organization import Organization
        from dios_workforce.registry import Registry

        token_file = self.root/'query.token'
        token_file.write_text(token)
        token_file.chmod(0o600)
        self.config.update(authorization_mode='external', access_service=dict(
            base_url=base_url, token_file=str(token_file), allow_loopback_http=True))
        registry = Registry(self.root/'state')
        try:
            organization = Organization(registry)
            organization.root('Test')
            for dep in ('A', 'B', 'C'):
                organization.save_department(dict(name=dep, active=True, expected_version=0), 'test', new_id=dep)
            member = organization.save_member(dict(name='Test', department_id='A', active=True, expected_version=0,
                memberships=[dict(department_id=d) for d in ('A', 'B')]), 'test')
            auth = Authorization(organization)
            auth.bind('mapped-admin', dict(member_id=member['id'], expected_version=0), 'test', self.config)
            group = auth.save_group(dict(name='Local', member_ids=[member['id']], active=True, expected_version=0), 'test')
            auth.grant(group['id'], dict(grants=[dict(role='organization_admin', department_ids=[])],
                                         expected_version=0), 'test')
        finally:
            registry.close()
        await self.client.aclose()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config)), base_url=self.origin)
        await self.login()
        session = (await self.client.get('/api/v1/auth/session')).json()
        return {'origin': self.origin, 'x-csrf-token': session['csrf_token']}

    async def test_external_scopes_revocation_and_unavailable_never_use_local_admin(self):
        bearer = self.root/'operator.token'
        bearer.write_text('test-only'*4)
        bearer.chmod(0o600)
        self.config['operators'][0]['token_file'] = str(bearer)
        headers = await self.external_app()
        scopes = {'A': ['non1.read', 'non1.manage'], 'B': ['non1.read']}
        async def service(request):
            body = json.loads(request.content)
            self.assertEqual(request.headers['authorization'], 'Bearer fixture-query')
            self.assertEqual((body['issuer'], body['subject']), (self.issuer, self.subject))
            self.assertNotIn('cookie', request.headers)
            scope = body['scope']['id']
            self.assertIn(scope, ('*', 'A', 'B'))
            if scope == 'B' and failure:
                if isinstance(failure, Exception):
                    raise failure
                return failure
            permissions = scopes.get(scope, [])
            return httpx.Response(200, json=dict(allowed=body['permission'] in permissions,
                roles=['test'] if permissions else [], permissions=permissions, grants=[],
                capabilities=['non1.manage', 'non1.organization.manage']))
        failure = None
        with patch.object(httpx.AsyncHTTPTransport, 'handle_async_request', side_effect=service):
            state = (await self.client.get('/api/v1/state')).json()
            self.assertEqual(state['access'], dict(department_ids=['A','B'], write_department_ids=['A'],
                                                    manage_hierarchy=False, sources=[]))
            async def create(d):
                return await self.client.post('/api/v1/spaces', json=dict(name='Test', department_id=d), headers=headers)
            space = (await create('A')).json()
            self.assertEqual((await create('B')).status_code, 403)
            self.assertEqual((await create('C')).status_code, 403)
            token = {'authorization': 'Bearer ' + bearer.read_text()}
            self.assertEqual((await self.client.get('/api/v1/state', headers=token)).status_code, 401)
            scopes.pop('A')
            self.assertEqual((await self.client.get('/api/non1/spaces')).json()['items'], [])
            self.assertEqual((await self.client.get('/api/v1/spaces/'+space['id'])).status_code, 403)
            scopes['A'] = ['non1.read', 'non1.manage']
            for failure in (httpx.ConnectError('offline'), httpx.ReadTimeout('timeout'),
                            httpx.Response(503), httpx.Response(200, json={'allowed':True})):
                self.assertEqual((await create('A')).status_code, 503)
            failure = None
            self.assertEqual(len((await self.client.get('/api/v1/spaces')).json()['items']), 1)

    async def test_local_inventory_without_access_service(self):
        from runpy import run_path
        compare = run_path(str(Path(__file__).resolve().parents[3]/'scripts/reconcile_access.py'))['compare']
        await self.external_app()
        config = dict(self.config, authorization_mode='local')
        config.pop('access_service')
        config['operators'] = [*config['operators'], dict(id='observer', role='reader', token_file='private'),
                               dict(id='unbound', role='admin', oidc_subject='private')]
        db = self.root/'state/registry.sqlite'
        before = db.read_bytes()
        with patch.object(httpx.AsyncHTTPTransport, 'handle_async_request', side_effect=AssertionError):
            report = await compare(config, local_only=True)
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(report['queried'], 0)
        self.assertEqual(report['blocked'], {'observer':'OIDC_REQUIRED', 'unbound':'NO_APPLICATION_ACCESS'})
        self.assertEqual(report['bearer_disabled'], ['observer'])
        self.assertTrue(report['local']['mapped-admin']['organization'])
        group, = report['groups']
        self.assertIn(report['bindings']['mapped-admin'], report['groups'][group]['members'])
        self.assertEqual(report['grant_sets'][group]['grants'][0]['role'], 'organization_admin')
        for value in ('private', self.subject, 'fixture-query'):
            self.assertNotIn(value, json.dumps(report))

    async def test_external_organization_admin_readonly_reconciliation_and_local_write_lock(self):
        from runpy import run_path
        from dios_workforce.registry import Registry
        compare = run_path(str(Path(__file__).resolve().parents[3]/'scripts/reconcile_access.py'))['compare']
        headers = await self.external_app()
        permissions = ['non1.read', 'non1.manage', 'non1.organization.manage']
        async def service(request):
            if revoke:
                registry = Registry(self.root/'state')
                with registry.db:
                    registry.db.execute('UPDATE non1_members SET active=0')
                registry.close()
            return httpx.Response(200, json=dict(allowed=json.loads(request.content)['permission'] in permissions,
                roles=['organization_admin'], permissions=permissions, grants=[], capabilities=permissions))
        revoke = False
        with patch.object(httpx.AsyncHTTPTransport, 'handle_async_request', side_effect=service):
            self.assertTrue((await self.client.get('/api/v1/state')).json()['access']['manage_hierarchy'])
            self.assertEqual((await self.client.get('/api/v1/authorization')).status_code, 403)
            self.assertEqual((await self.client.post('/api/non1/authorization/groups', json=dict(name='local'),
                                                      headers=headers)).status_code, 403)
            db = self.root/'state/registry.sqlite'
            before = db.read_bytes()
            report = await compare(self.config)
            self.assertEqual(report['queried'], 1)
            self.assertEqual(report['local_digest'], report['external_digest'])
            self.assertEqual(report['differences'], [])
            permissions.remove('non1.organization.manage')
            report = await compare(self.config)
            self.assertEqual(report['differences'][0]['external']['manage'], ['A', 'B'])
            self.assertNotIn(self.subject, json.dumps(report))
            self.assertEqual(db.read_bytes(), before)
            revoke = True
            self.assertEqual((await self.client.get('/api/v1/state')).status_code, 403)
            revoke = False
            self.assertEqual((await self.client.get('/api/v1/state')).status_code, 403)

    async def test_external_binding_cannot_be_missing_or_disagree_with_directory(self):
        from dios_workforce.organization import Organization
        from dios_workforce.registry import Registry

        await self.external_app()
        registry = Registry(self.root/'state')
        try:
            other = Organization(registry).save_member(dict(name='Other', department_id='A', active=True,
                                                            expected_version=0), 'test')
            with registry.db:
                registry.db.execute("INSERT INTO non1_directory_ownership VALUES (?, 'hr', 'users', 'u2')",
                                    (other['id'],))
        finally:
            registry.close()
        operator = self.config['operators'][0]
        operator['directory_binding'] = dict(source='hr', resource_id='u2')
        with patch.object(httpx.AsyncHTTPTransport, 'handle_async_request') as service:
            self.assertEqual((await self.client.get('/api/v1/state')).status_code, 403)
            del operator['directory_binding']
            registry = Registry(self.root/'state')
            with registry.db:
                registry.db.execute('DELETE FROM non1_access_bindings')
            registry.close()
            self.assertEqual((await self.client.get('/api/v1/state')).status_code, 403)
            service.assert_not_called()

    async def test_external_config_requires_explicit_source_and_protected_transport(self):
        for overrides in (dict(authorization_mode='unknown'), dict(authorization_mode='external'),
                          dict(authorization_mode='external', access_service=dict(
                              base_url='http://access.example.test', token_file='unused', allow_loopback_http=True))):
            with self.assertRaises(RegistryError):
                create_app(dict(self.config, **overrides))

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
