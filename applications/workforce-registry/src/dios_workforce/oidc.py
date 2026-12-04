"""OIDC relying party: Authlib owns the protocol; No.N1 owns opaque app sessions."""
import hashlib
from contextlib import contextmanager
import hmac
import ipaddress
import json
import math
import os
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import urlsplit

import httpx
from authlib.integrations.starlette_client import OAuth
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

    def delete(self, secret):
        with self.connect() as db:
            db.execute('DELETE FROM sessions WHERE key=?', (self.key(secret or ''),))


class OIDCLogin:
    cookie = 'non1_session'
    transaction_cookie = 'non1_login'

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
        self.max_age = cfg.get('session_seconds', 3600)
        check(type(self.max_age) is int and 60 <= self.max_age <= 28800, 'INVALID_SESSION_DURATION')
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
        if 'RS256' not in metadata.get('id_token_signing_alg_values_supported', []):
            raise OAuthError(error='unsupported_algorithm')
        # Restrict verification even if discovery advertises additional algorithms.
        self.client.server_metadata['id_token_signing_alg_values_supported'] = ['RS256']
        return metadata

    def operator(self, subject):
        return next((o for o in self.operators if o.get('oidc_subject') == subject and o.get('enabled', True)), None)

    @staticmethod
    def return_path(value):
        return value if (isinstance(value, str) and value.startswith('/') and not value.startswith('//')
                         and '\\' not in value and not any(ord(c) < 32 for c in value)
                         and not value.startswith('/api/') and len(value) <= 2048) else '/'

    def set_cookie(self, response, name, value, max_age):
        response.set_cookie(name, value, max_age=max_age, secure=self.secure, httponly=True, samesite='lax', path='/')

    def csrf(self, request, session):
        if request.headers.get('origin') != self.public_url or not hmac.compare_digest(
                request.headers.get('x-csrf-token', '').encode(), session['csrf'].encode()):
            raise HTTPException(403, 'CSRF_REQUIRED')

    async def authenticate(self, request):
        secret = request.cookies.get(self.cookie)
        session = self.store.get(secret, 'session')
        operator = self.operator(session['sub']) if session and session['issuer'] == self.issuer and session.get('client_id') == self.client_id else None
        if not session or not operator or operator['id'] != session['actor']:
            raise HTTPException(401, 'SESSION_EXPIRED')
        if request.method not in ('GET', 'HEAD'):
            self.csrf(request, session)
        # Check the standard UserInfo endpoint: disabled accounts/OP sessions fail closed.
        try:
            await self.metadata()
            info = await self.client.userinfo(token=session['token'])
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (400, 401, 403):
                self.store.delete(secret)
                raise HTTPException(401, 'SESSION_EXPIRED') from exc
            raise HTTPException(503, 'IDENTITY_UNAVAILABLE') from exc
        except (httpx.HTTPError, OAuthError, JoseError, ValueError, KeyError, RegistryError) as exc:
            raise HTTPException(503, 'IDENTITY_UNAVAILABLE') from exc
        if info.get('sub') != session['sub']:
            self.store.delete(secret)
            raise HTTPException(401, 'SESSION_EXPIRED')
        return operator, session

    def mount(self, app):
        @app.get('/api/v1/auth/login')
        async def login(request: Request):
            request.scope['session'] = {}
            try:
                await self.metadata()
                options = {'prompt': 'login'} if request.query_params.get('prompt') == 'login' else {}
                response = await self.client.authorize_redirect(request, self.callback, **options)
            except (httpx.HTTPError, OAuthError, JoseError, ValueError, KeyError, RegistryError):
                raise HTTPException(503, 'IDENTITY_UNAVAILABLE')
            self.store.delete(request.cookies.get(self.transaction_cookie))
            if options:
                self.store.delete(request.cookies.get(self.cookie))
                response.delete_cookie(self.cookie, path='/')
            pending = self.store.put('login', dict(state=request.session, next=self.return_path(request.query_params.get('next'))), time.time() + 300)
            self.set_cookie(response, self.transaction_cookie, pending, 300)
            return response

        @app.get('/api/v1/auth/callback')
        async def callback(request: Request):
            pending = self.store.get(request.cookies.get(self.transaction_cookie), 'login', consume=True)
            error = 'LOGIN_FAILED'
            try:
                if not pending:
                    raise OAuthError(error='missing_browser_transaction')
                if not request.query_params.get('code') or not request.query_params.get('state'):
                    raise OAuthError(error='missing_authorization_code')
                if request.query_params.get('iss', self.issuer) != self.issuer:
                    raise OAuthError(error='issuer_mismatch')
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
                expires = min(float(token['expires_at']), float(info['exp']), time.time() + self.max_age)
                if not math.isfinite(expires) or expires <= time.time():
                    raise OAuthError(error='expired_token')
                secret = self.store.put('session', dict(actor=operator['id'], issuer=self.issuer, client_id=self.client_id,
                    sub=info['sub'], csrf=secrets.token_urlsafe(32),
                    token={'access_token': token['access_token'], 'token_type': token.get('token_type', 'Bearer')}), expires)
                self.store.delete(request.cookies.get(self.cookie))
                response = RedirectResponse(self.return_path(pending['next']), status_code=303)
                self.set_cookie(response, self.cookie, secret, max(1, int(expires-time.time())))
            except (httpx.HTTPError, OAuthError, JoseError, ValueError, KeyError, TypeError, RegistryError):
                response = RedirectResponse('/?login_error=' + error, status_code=303)
            response.delete_cookie(self.transaction_cookie, path='/')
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
            return dict(enabled=True, authenticated=True, actor=operator['id'],
                        csrf_token=current['csrf'], expires_at=current['expires_at'])

        @app.post('/api/v1/auth/logout')
        async def logout(request: Request):
            # Local logout works during IdP outages and never recreates a session.
            current = self.store.get(request.cookies.get(self.cookie), 'session')
            if current:
                self.csrf(request, current)
            self.store.delete(request.cookies.get(self.cookie))
            self.store.delete(request.cookies.get(self.transaction_cookie))
            response = JSONResponse(dict(authenticated=False))
            response.delete_cookie(self.cookie, path='/')
            response.delete_cookie(self.transaction_cookie, path='/')
            return response
