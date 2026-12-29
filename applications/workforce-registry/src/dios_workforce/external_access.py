"""Read-only access-service checks and grant-set preparation for reconciliation."""
import asyncio
import json
from uuid import uuid4
import httpx

from .access import Access, AccessDenied
from .cli import load
from .authorization import directory_member, scim_group_id
from .registry import check


class AccessUnavailable(Exception):
    pass


def service_settings(config):
    cfg = config.get('access_service')
    check(config.get('oidc') and isinstance(cfg, dict) and isinstance(cfg.get('base_url'), str)
          and isinstance(cfg.get('token_file'), str) and cfg['token_file'], 'ACCESS_SERVICE_REQUIRED')
    url = httpx.URL(cfg['base_url'])
    check(url.host and not url.userinfo and not url.query and not url.fragment and url.path == '/'
          and (url.scheme == 'https' or (url.scheme == 'http' and cfg.get('allow_loopback_http') is True
               and url.host in ('127.0.0.1', '::1', 'localhost'))), 'ACCESS_SERVICE_HTTPS_REQUIRED')
    return dict(cfg)


def external_scope(authorization, operator):
    scope = authorization.member_scope(operator)
    if not scope or not scope[0]:
        raise AccessDenied('NO_APPLICATION_ACCESS')
    directory = operator.get('directory_binding')
    if directory and directory_member(authorization.db, directory) != scope[0]:
        raise AccessDenied('DIRECTORY_BINDING_MISMATCH')
    return scope


async def _permissions(client, issuer, subject, permission, scope):
    payload = dict(issuer=issuer, subject=subject, permission=permission, scope=scope)
    try:
        res = await client.post('/v1/applications/non1/decisions', json=payload,
                                timeout=4, follow_redirects=False)
        if res.status_code != 200:
            raise AccessUnavailable
        data = res.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise AccessUnavailable from exc
    def strings(values):
        return isinstance(values, list) and all(isinstance(v, str) and v for v in values)

    if not (isinstance(data, dict) and type(data.get('allowed')) is bool
            and isinstance(data.get('grants'), list)
            and all(isinstance(g, dict) and strings([g.get('role_id'), g.get('scope_type'), g.get('scope_id')])
                    and strings(g.get('permissions')) for g in data['grants'])
            and all(strings(data.get(k)) for k in ('roles', 'permissions', 'capabilities'))
            and data['allowed'] == (permission in data['permissions'])):
        raise AccessUnavailable
    return data['permissions'] if data['allowed'] else []


async def decision(client, *, issuer, subject, department, write=False, strict=False):
    """Use a scoped backend client and a verified OIDC subject, never a group claim."""
    if not all(isinstance(v, str) and v.strip() for v in (issuer, subject, department)) or department == '*':
        return False
    permission = 'non1.manage' if write else 'non1.read'
    try:
        return bool(await _permissions(client, issuer, subject, permission, dict(type='department', id=department)))
    except AccessUnavailable:
        if strict:
            raise
        return False


async def resolve(cfg, issuer, operator, affiliations):
    """Resolve a single subject. A failed query invalidates the complete projection."""
    subject = operator['oidc_subject']
    result = dict(account_ids=operator.get('account_ids', []), permission_sources=[])
    try:
        token = load(cfg['token_file'], private=True).decode().strip()
        if not token:
            raise AccessUnavailable
        async with asyncio.timeout(4), httpx.AsyncClient(base_url=cfg['base_url'], trust_env=False,
                headers={'Authorization': 'Bearer ' + token}) as client:
            permissions = await _permissions(client, issuer, subject, 'non1.organization.manage',
                                             dict(type='*', id='*'))
            if permissions:
                if not {'non1.read', 'non1.manage'} <= set(permissions):
                    raise AccessUnavailable
                return dict(result, role='admin', write_department_ids=None)
            read, write = [], []
            for department in sorted(affiliations):
                args = dict(issuer=issuer, subject=subject, department=department, strict=True)
                if await decision(client, **args):
                    read.append(department)
                    if await decision(client, write=True, **args):
                        write.append(department)
    except (TimeoutError, OSError, ValueError) as exc:
        raise AccessUnavailable from exc
    return dict(result, role='admin' if write else 'reader', department_ids=read, write_department_ids=write)


def mapped_group(authorization, group_id, source, resource):
    """A local group can only map to an explicitly selected, equivalent SCIM group."""
    groups = {g['id']: g for g in authorization.groups()}
    group = groups.get(group_id)
    target = groups.get(scim_group_id(source, resource))
    check(group and group['active'] and target and target['source'] == source
          and (group['source'] is None or group_id == target['id']), 'ACCESS_GROUP_MAPPING_REQUIRED')
    row = authorization.db.execute(
        "SELECT payload FROM non1_directory_resources WHERE source=? AND kind='groups' AND resource_id=?",
        (source, resource)).fetchone()
    check(row and len(json.loads(row['payload'])['members']) == len(target['member_ids'])
          and set(group['member_ids']) == set(target['member_ids']), 'ACCESS_GROUP_MEMBERS_MISMATCH')
    check(group_id == target['id'] or not target['grants'], 'ACCESS_GROUP_ALREADY_GRANTED')
    return group


async def prepare_grant_set(authorization, oidc, request, *, actor, group_id, source, resource, version):
    """Build the management request only. No live grant write or local fallback."""
    check(request.method == 'PUT' and not request.headers.get('authorization'), 'OIDC_SESSION_REQUIRED')
    operator, session = await oidc.authenticate(request)
    check(actor == operator['id'], 'OIDC_ACTOR_MISMATCH')
    Access(authorization.resolve(operator)).require_hierarchy()
    group = mapped_group(authorization, group_id, source, resource)
    items = []
    for grant in group['grants']:
        role = grant['role']
        if role == 'organization_admin':
            items.append(dict(role=role, scope=dict(type='*', id='*')))
        else:
            for department in grant['department_ids']:
                authorization.o.active('departments', department)
                items.append(dict(role=role, scope=dict(type='department', id=department)))
    return dict(principalKind='group', issuer=oidc.issuer, subject=resource,
                expectedVersion=version, items=items, operatorSubject=session['sub'], requestId=uuid4().hex)


async def semantic_proof(cfg, issuer, operator, department):
    """Confirm the exact departmental read grant and its generation outside the registry lock."""
    try:
        token = load(cfg['token_file'], private=True).decode().strip()
        verifier = load(cfg['grant_reader_file'], private=True).decode().strip()
        subject = operator['oidc_subject']
        if not token or not verifier or token == verifier:
            raise AccessUnavailable
        base = cfg['base_url'].rstrip('/') + '/v1/applications/non1/'
        principal = dict(issuer=issuer, subject=subject)
        async with asyncio.timeout(6), httpx.AsyncClient(base_url=base, trust_env=False) as client:
            def auth(key):
                return {'Authorization': 'Bearer ' + key}

            async def grants(key, group=False):
                data = dict(issuer=issuer, subject=key, principalKind='group' if group else 'user')
                res = await client.post('grant-set', json=data, headers=auth(verifier))
                item = res.raise_for_status().json()
                if type(item['version']) is not int or item['version'] < 0 or not isinstance(item['items'],list):
                    raise AccessUnavailable
                return item

            before = await grants(subject)
            request = dict(principal, permission='non1.read', scope=dict(type='department', id=department))
            response = await client.post('decisions', json=request, headers=auth(token))
            data = response.raise_for_status().json()
            if data['allowed'] is not True or 'non1.read' not in data['permissions']:
                return None
            roles = (await client.get('roles', headers=auth(verifier))).raise_for_status().json()
            versions = {r['id']:r for r in roles['items']}
            evidence = []
            for row in data['grants']:
                if (row['scope_type'],row['scope_id']) != ('department',department) or 'non1.read' not in row['permissions']:
                    continue
                group = row.get('subject')
                grant = await grants(group,True) if group else before
                role = versions[row['role_id']]
                if (role['permissions'] != row['permissions'] or type(role['version']) is not int
                    or dict(role=row['role_id'],scope=request['scope']) not in grant['items']):
                    raise AccessUnavailable
                evidence.append((group or '',grant['version'],role['id'],role['version']))
            if before != await grants(subject):
                raise AccessUnavailable
            return sorted(evidence) or None
    except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, TimeoutError) as exc:
        raise AccessUnavailable from exc
