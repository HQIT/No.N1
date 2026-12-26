"""Read-only access-service checks and grant-set preparation for reconciliation."""
import json
from uuid import uuid4
import httpx

from .access import Access
from .authorization import scim_group_id
from .registry import check


async def decision(client, *, issuer, subject, department, write=False):
    """Use a scoped backend client and a verified OIDC subject, never a group claim."""
    if not all(isinstance(v, str) and v.strip() for v in (issuer, subject, department)) or department == '*':
        return False
    permission = 'non1.manage' if write else 'non1.read'
    payload = dict(issuer=issuer, subject=subject, permission=permission,
                   scope=dict(type='department', id=department))
    try:
        res = await client.post('/v1/applications/non1/decisions', json=payload,
                                timeout=4, follow_redirects=False)
        if res.status_code != 200:
            return False
        data = res.json()
    except (httpx.HTTPError, ValueError):
        return False
    return (isinstance(data, dict) and data.get('allowed') is True
            and all(isinstance(data.get(k), list) for k in ('roles', 'grants', 'permissions', 'capabilities'))
            and all(isinstance(v, str) for v in data['permissions'])
            and permission in data['permissions'])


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
