"""Changed-point renewal, idle expiry and RFC 7009 client tests."""
import asyncio
import json
import time
import unittest
from urllib.parse import parse_qs

import httpx
from dios_workforce.oidc import SessionStore
from dios_workforce.service import create_app
import test_oidc_login as base


class RenewalTests(unittest.IsolatedAsyncioTestCase):
    start = base.OIDCLoginTests.start
    callback = base.OIDCLoginTests.callback
    login = base.OIDCLoginTests.login

    async def asyncSetUp(self):
        self.refreshes = 0
        self.renewal = 'refresh-secret-0'
        self.revoked = False
        self.refresh_error = None
        self.bad_refresh_subject = False
        self.omit_refresh = False
        self.userinfo_unavailable = False
        self.revocations = []
        self.refresh_started = asyncio.Event()
        await base.OIDCLoginTests.asyncSetUp(self)
        self.store = SessionStore(self.root/'state'/'auth')

    async def asyncTearDown(self):
        await base.OIDCLoginTests.asyncTearDown(self)

    async def provider(self, request):
        if request.url.path == '/token' and parse_qs(request.content.decode()).get('grant_type') == ['refresh_token']:
            if self.unavailable:
                raise httpx.ConnectError('offline', request=request)
            form = parse_qs(request.content.decode())
            self.assertTrue(request.headers['authorization'].startswith('Basic '))
            self.refresh_started.set()
            await asyncio.sleep(.03)
            if self.revoked or self.refresh_error:
                return httpx.Response(400, json={'error': self.refresh_error or 'invalid_grant'})
            self.assertEqual(form['refresh_token'], [self.renewal])
            self.refreshes += 1
            self.renewal = 'refresh-secret-'+str(self.refreshes)
            value = dict(access_token='upstream-secret', token_type='Bearer', expires_in=300)
            if not self.omit_refresh:
                value['refresh_token'] = self.renewal
            if self.bad_refresh_subject:
                from joserfc import jwt
                value['id_token'] = jwt.encode({'alg':'RS256','kid':'test-key'},
                    dict(iss=self.issuer,sub='another-user',aud='non1',iat=int(time.time()),exp=int(time.time())+300), self.key)
            return httpx.Response(200, json=value)
        if request.url.path == '/revoke':
            if self.unavailable:
                raise httpx.ConnectError('offline', request=request)
            self.assertTrue(request.headers['authorization'].startswith('Basic '))
            form=parse_qs(request.content.decode())
            self.assertEqual(form['token_type_hint'],['refresh_token'])
            self.revocations.append(form['token'][0]);self.revoked=True
            return httpx.Response(200, json={})
        if request.url.path == '/userinfo' and self.userinfo_unavailable:
            raise httpx.ConnectError('userinfo offline', request=request)
        response = base.OIDCLoginTests.provider(self, request)
        if request.url.path.endswith('/.well-known/openid-configuration'):
            return httpx.Response(200,json=dict(response.json(),revocation_endpoint=self.issuer+'/revoke'))
        if request.url.path == '/token':
            return httpx.Response(200,json=dict(response.json(),refresh_token=self.renewal))
        return response

    def stored(self):
        return self.store.get(self.client.cookies.get('non1_session'),'session')

    def change(self, **changes):
        row=self.stored();row.update(changes)
        self.assertTrue(self.store.update(self.client.cookies.get('non1_session'),row))

    def due(self):
        row=self.stored();row['token']['expires_at']=time.time()-1
        self.change(token=row['token'])

    def headers(self):
        return {'Origin':self.origin,'X-CSRF-Token':self.stored()['csrf']}

    async def test_refresh_rotation_and_parallel_requests_across_app_instances(self):
        await self.login();before=self.stored();self.due()
        # Independent app objects share the same persisted session and local lock.
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config)),base_url=self.origin,cookies=self.client.cookies) as other:
            results=await asyncio.gather(*[(other if n%2 else self.client).get('/api/v1/auth/session') for n in range(8)])
        self.assertTrue(all(r.status_code==200 and r.json()['authenticated'] for r in results))
        self.assertEqual(self.refreshes,1)
        after=self.stored()
        self.assertEqual(after['token']['refresh_token'],self.renewal)
        self.assertEqual(after['expires_at'],before['expires_at'])
        self.assertEqual(after['idle_expires_at'],before['idle_expires_at'])
        self.assertGreater(after['expires_at']-time.time(),28000)
        self.assertNotIn('refresh-secret',json.dumps([r.json() for r in results]))

    async def test_idle_activity_csrf_polling_and_absolute_expiry(self):
        await self.login();absolute=self.stored()['expires_at']
        self.change(idle_expires_at=time.time()+80)
        before=self.stored()['idle_expires_at']
        await self.client.get('/api/v1/auth/session')
        self.assertEqual(self.stored()['idle_expires_at'],before)
        self.assertEqual((await self.client.post('/api/v1/auth/activity',json={})).status_code,403)
        r=await self.client.post('/api/v1/auth/activity',json={},headers=self.headers())
        self.assertEqual(r.status_code,200);self.assertGreater(r.json()['expires_at']-time.time(),1790)
        self.assertEqual(self.stored()['expires_at'],absolute)
        self.change(idle_expires_at=time.time()-1)
        self.assertFalse((await self.client.get('/api/v1/auth/session')).json()['authenticated'])
        await self.login()
        with self.store.connect() as db:
            db.execute("UPDATE sessions SET expires=? WHERE kind='session'",(time.time()-1,))
        self.assertEqual((await self.client.post('/api/v1/auth/activity',json={},headers={'Origin':self.origin,'X-CSRF-Token':'old'})).status_code,401)

    async def test_refresh_outage_recovery_invalid_grant_and_permission_change(self):
        await self.login();self.due();sid=self.client.cookies.get('non1_session')
        self.unavailable=True
        self.assertEqual((await self.client.get('/api/v1/state')).status_code,503)
        self.assertIsNotNone(self.stored())
        self.unavailable=False
        self.assertEqual((await self.client.get('/api/v1/state')).status_code,200)
        self.assertEqual(self.client.cookies.get('non1_session'),sid)
        self.due();self.refresh_error='invalid_grant'
        self.assertEqual((await self.client.get('/api/v1/state')).status_code,401)
        self.assertIsNone(self.stored())
        self.refresh_error=None
        await self.login();self.due();self.config['operators'][0]['enabled']=False
        self.assertEqual((await self.client.get('/api/v1/state')).status_code,401)

    async def test_logout_revokes_latest_rotation_and_prevents_resurrection(self):
        await self.login();headers=self.headers();sid=self.client.cookies.get('non1_session');self.due()
        operation=asyncio.create_task(self.client.get('/api/v1/auth/session'))
        await self.refresh_started.wait()
        result=await self.client.post('/api/v1/auth/logout',json={},headers=headers)
        await operation
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.revocations,[self.renewal])
        self.assertIsNone(self.store.get(sid,'session'))
        self.client.cookies.set('non1_session',sid)
        self.assertEqual((await self.client.get('/api/v1/state')).status_code,401)

    async def test_local_logout_during_provider_outage(self):
        await self.login();headers=self.headers();sid=self.client.cookies.get('non1_session')
        self.unavailable=True
        self.assertEqual((await self.client.post('/api/v1/auth/logout',json={},headers=headers)).status_code,200)
        self.assertIsNone(self.store.get(sid,'session'))

    async def test_optional_refresh_token_preserved_and_changed_subject_rejected(self):
        await self.login();original=self.stored()['token']['refresh_token'];self.omit_refresh=True;self.due()
        self.assertEqual((await self.client.get('/api/v1/state')).status_code,200)
        self.assertEqual(self.stored()['token']['refresh_token'],original)
        self.renewal=original;self.bad_refresh_subject=True;self.due()
        response=await self.client.get('/api/v1/state')
        self.assertEqual(response.status_code,401)
        self.assertIsNone(self.stored())
    async def test_rotated_token_survives_userinfo_outage(self):
        await self.login();self.due();self.userinfo_unavailable=True
        self.assertEqual((await self.client.get('/api/v1/state')).status_code,503)
        self.assertEqual(self.refreshes,1)
        self.assertEqual(self.stored()['token']['refresh_token'],self.renewal)
        self.userinfo_unavailable=False
        self.assertEqual((await self.client.get('/api/v1/state')).status_code,200)
        self.assertEqual(self.refreshes,1)

    async def test_legacy_short_session_configuration(self):
        from dios_workforce.oidc import OIDCLogin
        self.config['oidc']['session_seconds']=60
        login=OIDCLogin(self.config)
        self.assertEqual((login.max_age,login.idle_age),(60,60))
