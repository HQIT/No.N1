"""OIDC relying party: Authlib owns the protocol; No.N1 owns opaque app sessions."""
import asyncio
import fcntl
import hashlib
from contextlib import contextmanager, asynccontextmanager
import hmac
import ipaddress
import json
import math
import re
import os
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import urlsplit

import httpx
from authlib.integrations.starlette_client import OAuth
from authlib.integrations.httpx_client import AsyncOAuth2Client
from authlib.common.errors import AuthlibBaseError
from authlib.integrations.base_client.errors import OAuthError
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from joserfc.errors import JoseError

from .cli import load
from .registry import check, RegistryError


class SessionStore:
    """Private local BFF state, separate from organization and execution records."""
    def __init__(self, directory):
        path = Path(directory)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        check(not path.is_symlink() and path.stat().st_uid == os.getuid()
              and not path.stat().st_mode & 0o077, 'PRIVATE_AUTH_DIRECTORY_REQUIRED')
        self.path = path / 'browser-sessions.sqlite'
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        info = os.fstat(fd)
        os.close(fd)
        check(info.st_uid == os.getuid() and not info.st_mode & 0o077, 'PRIVATE_AUTH_FILE_REQUIRED')
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS sessions (key TEXT PRIMARY KEY, kind TEXT NOT NULL, expires REAL NOT NULL, data TEXT NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires)')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def key(secret):
        return hashlib.sha256(secret.encode()).hexdigest()

    def put(self, kind, data, expires):
        secret = secrets.token_urlsafe(32)
        with self.connect() as db:
            db.execute('DELETE FROM sessions WHERE expires<=?', (time.time(),))
            if db.execute('SELECT count(*) FROM sessions WHERE kind=?', (kind,)).fetchone()[0] >= 10000:
                raise HTTPException(503, 'AUTH_CAPACITY_REACHED')
            db.execute('INSERT INTO sessions VALUES (?,?,?,?)', (self.key(secret), kind, expires, json.dumps(data)))
        return secret

    def get(self, secret, kind, *, consume=False):
        if not secret or len(secret) > 128:
            return None
        with self.connect() as db:
            if consume:
                row = db.execute('DELETE FROM sessions WHERE key=? AND kind=? RETURNING expires,data',
                                 (self.key(secret), kind)).fetchone()
            else:
                row = db.execute('SELECT expires,data FROM sessions WHERE key=? AND kind=?',
                                 (self.key(secret), kind)).fetchone()
        return dict(json.loads(row[1]), expires_at=row[0]) if row and row[0] > time.time() else None

    def update(self, secret, data):
        data = dict(data)
        expires = data.pop('expires_at')
        with self.connect() as db:
            return db.execute('UPDATE sessions SET data=? WHERE key=? AND kind=? AND expires=? AND expires>?',
                              (json.dumps(data), self.key(secret), 'session', expires, time.time())).rowcount == 1

    @asynccontextmanager
    async def locked(self, secret):
        # Bounded local OS locks serialize refresh/logout across local workers.
        path = self.path.parent / ('session-lock-' + str(int(self.key(secret)[:4], 16) % 64))
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            deadline = time.monotonic() + 15
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise HTTPException(503, 'IDENTITY_UNAVAILABLE')
                    await asyncio.sleep(.02)
            yield
        finally:
            os.close(fd)

    def delete(self, secret):
        with self.connect() as db:
            db.execute('DELETE FROM sessions WHERE key=?', (self.key(secret or ''),))


class OIDCLogin:
    cookie = 'non1_session'
    transaction_cookie = 'non1_login'
    transaction_path = '/api/v1/auth'

    def __init__(self, config):
        cfg = config['oidc']
        self.issuer = cfg['issuer']
        self.public_url = cfg['public_url']
        self.local_http = cfg.get('allow_loopback_http', False) is True
        self.development_origins = cfg.get('development_http_origins', [])
        check(isinstance(self.development_origins, list) and len(self.development_origins) <= 8
              and (self.local_http or not self.development_origins), 'INVALID_DEVELOPMENT_ORIGINS')
        for origin in self.development_origins:
            parsed = urlsplit(origin)
            try:
                address = ipaddress.ip_address(parsed.hostname or '')
                private = any(address in ipaddress.ip_network(network) for network in
                              ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', 'fc00::/7'))
            except ValueError:
                private = False
            check(private and parsed.scheme == 'http' and not parsed.path and not parsed.query
                  and not parsed.fragment and not parsed.username and not parsed.password,
                  'INVALID_DEVELOPMENT_ORIGINS')
        self.validate_url(self.issuer)
        self.validate_url(self.public_url)
        check(urlsplit(self.public_url).path in ('', '/') and not self.public_url.endswith('/'), 'OIDC_PUBLIC_ORIGIN_REQUIRED')
        self.secure = urlsplit(self.public_url).scheme == 'https'
        self.callback = self.public_url + '/api/v1/auth/callback'
        self.client_id = cfg['client_id']
        self.max_age = cfg.get('session_seconds', 28800)
        check(type(self.max_age) is int and 60 <= self.max_age <= 28800, 'INVALID_SESSION_DURATION')
        self.idle_age = cfg.get('idle_seconds', min(1800, self.max_age))
        check(type(self.idle_age) is int and 60 <= self.idle_age <= self.max_age, 'INVALID_IDLE_DURATION')
        self.operators = config['operators']
        subjects = [o['oidc_subject'] for o in self.operators if o.get('oidc_subject')]
        check(subjects and len(set(subjects)) == len(subjects), 'OIDC_SUBJECT_MAPPING_REQUIRED')
        check(all(isinstance(s, str) and 0 < len(s) <= 255 for s in subjects), 'INVALID_OIDC_SUBJECT')
        Path(config['state_dir']).mkdir(mode=0o700, parents=True, exist_ok=True)
        self.store = SessionStore(Path(config['state_dir']) / 'auth')
        client_secret = load(cfg['client_secret_file'], private=True).decode().strip()
        check(bool(client_secret) and isinstance(self.client_id, str) and bool(self.client_id), 'OIDC_CLIENT_REQUIRED')
        self.client = OAuth().register(
            name='enterprise', client_id=self.client_id, client_secret=client_secret,
            server_metadata_url=self.issuer.rstrip('/') + '/.well-known/openid-configuration',
            client_kwargs={'scope': 'openid profile', 'code_challenge_method': 'S256',
                           'token_endpoint_auth_method': 'client_secret_basic', 'timeout': 10.0},
        )

    def validate_url(self, value):
        p = urlsplit(value)
        check(bool(p.hostname) and not p.username and not p.password and not p.query and not p.fragment
              and (p.scheme == 'https' or (self.local_http and p.scheme == 'http'
                   and (p.hostname in ('localhost', '127.0.0.1', '::1')
                        or p.scheme + '://' + p.netloc in self.development_origins))), 'OIDC_HTTPS_REQUIRED')

    async def metadata(self):
        metadata = await self.client.load_server_metadata()
        if metadata.get('issuer') != self.issuer:
            raise OAuthError(error='issuer_mismatch')
        for key in ('authorization_endpoint', 'token_endpoint', 'userinfo_endpoint', 'jwks_uri'):
            self.validate_url(metadata[key])
        if metadata.get('revocation_endpoint'):
            self.validate_url(metadata['revocation_endpoint'])
        if 'RS256' not in metadata.get('id_token_signing_alg_values_supported', []):
            raise OAuthError(error='unsupported_algorithm')
        # Restrict verification even if discovery advertises additional algorithms.
        self.client.server_metadata['id_token_signing_alg_values_supported'] = ['RS256']
        return metadata

    def operator(self, subject):
        return next((o for o in self.operators if o.get('oidc_subject') == subject and o.get('enabled', True)), None)

    @staticmethod
    def return_path(value):
        if isinstance(value, str) and re.fullmatch(r"/api/v1/work-items/[A-Za-z0-9_-]{1,128}/desk(?:/approvals)?", value):
            return value
        return value if (isinstance(value, str) and value.startswith('/') and not value.startswith('//')
                         and '\\' not in value and not any(ord(c) < 32 for c in value)
                         and not value.startswith('/api/') and len(value) <= 2048) else '/'

    def set_cookie(self, response, name, value, max_age, path='/'):
        response.set_cookie(name, value, max_age=max_age, secure=self.secure, httponly=True, samesite='lax', path=path)

    def csrf(self, request, session):
        if request.headers.get('origin') != self.public_url or not hmac.compare_digest(
                request.headers.get('x-csrf-token', '').encode(), session['csrf'].encode()):
            raise HTTPException(403, 'CSRF_REQUIRED')

    async def revoke(self, token):
        if not token.get('refresh_token'):
            return
        metadata = await self.metadata()
        endpoint = metadata.get('revocation_endpoint')
        if endpoint:
            async with AsyncOAuth2Client(self.client_id, self.client.client_secret,
                                         **self.client.client_kwargs) as client:
                response = await client.revoke_token(endpoint, token=token['refresh_token'],
                                                     token_type_hint='refresh_token')
                response.raise_for_status()

    async def renew(self, session):
        token = session['token']
        if float(token.get('expires_at', session['expires_at'])) > time.time() + 30:
            return
        if not token.get('refresh_token'):
            if float(token.get('expires_at', session['expires_at'])) <= time.time():
                raise HTTPException(401, 'SESSION_EXPIRED')
            return
        metadata = await self.metadata()
        async with AsyncOAuth2Client(self.client_id, self.client.client_secret,
                                     **self.client.client_kwargs) as client:
            renewed = await client.refresh_token(metadata['token_endpoint'], refresh_token=token['refresh_token'])
        expiry = float(renewed['expires_at'])
        if not renewed.get('access_token') or not math.isfinite(expiry) or expiry <= time.time():
            raise ValueError('Invalid refreshed token')
        if renewed.get('id_token'):
            # OIDC 12.2: a refreshed ID token is optional; subject/issuer must stay bound.
            claims = await self.client.parse_id_token(renewed, nonce=None, leeway=0,
                claims_options={'iss': {'essential': True, 'value': self.issuer},
                                'sub': {'essential': True, 'value': session['sub']},
                                'exp': {'essential': True}})
            if claims.get('nonce') is not None and claims['nonce'] != session.get('nonce'):
                raise OAuthError(error='identity_changed')
        session['token'] = {k: renewed[k] for k in ('access_token','token_type','expires_at','refresh_token') if k in renewed}

    async def authenticate(self, request, *, activity=False):
        secret = request.cookies.get(self.cookie)
        if not secret or len(secret) > 128:
            raise HTTPException(401, 'SESSION_EXPIRED')
        async with self.store.locked(secret):
            session = self.store.get(secret, 'session')
            operator = self.operator(session['sub']) if session and session['issuer'] == self.issuer and session.get('client_id') == self.client_id else None
            if not session or not operator or operator['id'] != session['actor'] or session.get('idle_expires_at', session['expires_at']) <= time.time():
                self.store.delete(secret)
                raise HTTPException(401, 'SESSION_EXPIRED')
            if request.method not in ('GET', 'HEAD'):
                self.csrf(request, session)
            try:
                await self.metadata()
                await self.renew(session)
                # Persist rotated credentials before any subsequent network operation.
                if not self.store.update(secret, session):
                    raise HTTPException(401, 'SESSION_EXPIRED')
                info = await self.client.userinfo(token={k:v for k,v in session['token'].items() if k in ('access_token','token_type')})
            except HTTPException as exc:
                if exc.status_code == 401:
                    self.store.delete(secret)
                raise
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (400, 401, 403):
                    self.store.delete(secret)
                    raise HTTPException(401, 'SESSION_EXPIRED') from exc
                raise HTTPException(503, 'IDENTITY_UNAVAILABLE') from exc
            except AuthlibBaseError as exc:
                if exc.error in ('invalid_grant', 'invalid_token', 'identity_changed'):
                    self.store.delete(secret)
                    raise HTTPException(401, 'SESSION_EXPIRED') from exc
                raise HTTPException(503, 'IDENTITY_UNAVAILABLE') from exc
            except JoseError as exc:
                self.store.delete(secret)
                raise HTTPException(401, 'SESSION_EXPIRED') from exc
            except (httpx.HTTPError, ValueError, KeyError, RegistryError) as exc:
                raise HTTPException(503, 'IDENTITY_UNAVAILABLE') from exc
            if info.get('sub') != session['sub']:
                self.store.delete(secret)
                raise HTTPException(401, 'SESSION_EXPIRED')
            if activity:
                session['idle_expires_at'] = min(time.time() + self.idle_age, session['expires_at'])
                if not self.store.update(secret, session):
                    raise HTTPException(401, 'SESSION_EXPIRED')
            return operator, session

    @staticmethod
    def session_view(operator, current):
        return dict(enabled=True, authenticated=True, actor=operator['id'], csrf_token=current['csrf'],
                    expires_at=min(current['expires_at'], current.get('idle_expires_at', current['expires_at'])))

    def login_cookie(self, state):
        return self.transaction_cookie + '_' + self.store.key(state)[:32]

    async def begin_login(self, request, target, prompt, *, retry=False):
        state = secrets.token_urlsafe(32)
        request.scope['session'] = {}
        try:
            await self.metadata()
            options = {'prompt': 'login'} if prompt else {}
            response = await self.client.authorize_redirect(request, self.callback, state=state, **options)
        except (httpx.HTTPError, OAuthError, JoseError, ValueError, KeyError, RegistryError):
            raise HTTPException(503, 'IDENTITY_UNAVAILABLE')
        if prompt and not retry:
            self.store.delete(request.cookies.get(self.cookie))
            response.delete_cookie(self.cookie, path='/')
        # Only the return route survives expiry. PKCE and nonce expire after five minutes.
        pending = self.store.put('login', dict(state=request.session), time.time() + 300)
        route = self.store.put('login_return', dict(state=state, pending=pending, next=target,
            prompt=prompt, retry=retry), time.time() + self.max_age)
        self.set_cookie(response, self.login_cookie(state), route, self.max_age, self.transaction_path)
        return response

    def mount(self, app):
        @app.get('/api/v1/auth/login')
        async def login(request: Request):
            return await self.begin_login(request, self.return_path(request.query_params.get('next')),
                                          request.query_params.get('prompt') == 'login')

        @app.get('/api/v1/auth/callback')
        async def callback(request: Request):
            state = request.query_params.get('state', '')
            name = self.login_cookie(state)
            route = self.store.get(request.cookies.get(name), 'login_return', consume=True)
            error = 'LOGIN_FAILED'
            try:
                if not route and request.query_params.get('error') == 'login_required':
                    return RedirectResponse('/', status_code=303)
                if not route or route['state'] != state:
                    raise OAuthError(error='missing_browser_transaction')
                pending = self.store.get(route['pending'], 'login', consume=True)
                if request.query_params.get('iss', self.issuer) != self.issuer:
                    raise OAuthError(error='issuer_mismatch')
                reason = request.query_params.get('error')
                code = request.query_params.get('code')
                if not route['retry'] and ((reason == 'login_required' and not code)
                                          or (not pending and code and reason is None)):
                    response = await self.begin_login(request, route['next'], route['prompt'], retry=True)
                    response.delete_cookie(name, path=self.transaction_path)
                    return response
                if not pending or reason is not None:
                    raise OAuthError(error='invalid_login_response')
                if not code:
                    raise OAuthError(error='missing_authorization_code')
                request.scope['session'] = pending['state']
                await self.metadata()
                token = await self.client.authorize_access_token(
                    request, claims_options={'iss': {'essential': True, 'value': self.issuer},
                                             'sub': {'essential': True}, 'exp': {'essential': True}}, leeway=0)
                info = token.get('userinfo')
                if not token.get('id_token') or not info or not token.get('access_token'):
                    raise OAuthError(error='missing_identity')
                operator = self.operator(info['sub'])
                if not operator:
                    error = 'ACCOUNT_NOT_AUTHORIZED'
                    raise OAuthError(error='unmapped_subject')
                expires = min(float(token['expires_at']), float(info['exp']))
                if not math.isfinite(expires) or expires <= time.time():
                    raise OAuthError(error='expired_token')
                # ID token expiry validates authentication; it is not the app-session deadline.
                absolute = time.time() + self.max_age if token.get('refresh_token') else min(expires, time.time()+self.max_age)
                secret = self.store.put('session', dict(actor=operator['id'], issuer=self.issuer, client_id=self.client_id,
                    sub=info['sub'], nonce=info.get('nonce'), csrf=secrets.token_urlsafe(32),
                    idle_expires_at=min(absolute, time.time()+self.idle_age),
                    token={k: token[k] for k in ('access_token','token_type','expires_at','refresh_token') if k in token}), absolute)
                self.store.delete(request.cookies.get(self.cookie))
                response = RedirectResponse(self.return_path(route['next']), status_code=303)
                self.set_cookie(response, self.cookie, secret, max(1, int(absolute-time.time())))
            except (httpx.HTTPError, OAuthError, JoseError, ValueError, KeyError, TypeError, RegistryError):
                response = RedirectResponse('/?login_error=' + error, status_code=303)
            response.delete_cookie(name, path=self.transaction_path)
            return response

        @app.get('/api/v1/auth/session')
        async def session(request: Request):
            if not request.cookies.get(self.cookie):
                return dict(enabled=True, authenticated=False)
            try:
                operator, current = await self.authenticate(request)
            except HTTPException as exc:
                if exc.status_code != 401:
                    raise
                response = JSONResponse(dict(enabled=True, authenticated=False))
                response.delete_cookie(self.cookie, path='/')
                return response
            return self.session_view(operator, current)

        @app.post('/api/v1/auth/activity')
        async def activity(request: Request):
            operator, current = await self.authenticate(request, activity=True)
            return self.session_view(operator, current)

        @app.post('/api/v1/auth/logout')
        async def logout(request: Request):
            # Local logout works during IdP outages and never recreates a session.
            secret = request.cookies.get(self.cookie)
            if secret and len(secret) <= 128:
                async with self.store.locked(secret):
                    current = self.store.get(secret, 'session')
                    if current:
                        self.csrf(request, current)
                    self.store.delete(secret)
                    if current:
                        try:
                            await self.revoke(current['token'])
                        except (httpx.HTTPError, AuthlibBaseError, JoseError, ValueError, KeyError, RegistryError):
                            # Local logout still completes during provider outages.
                            pass
            response = JSONResponse(dict(authenticated=False))
            response.delete_cookie(self.cookie, path='/')
            for name, value in request.cookies.items():
                if name.startswith(self.transaction_cookie + '_'):
                    route = self.store.get(value, 'login_return', consume=True)
                    if route:
                        self.store.delete(route['pending'])
                    response.delete_cookie(name, path=self.transaction_path)
            return response
