"""SCIM 2.0 full collection reader for reviewed No.N+1 directory imports."""
import asyncio
import json

import httpx

from .scim import ScimClient, SyncError, body, retry_seconds
from .mapping import GROUP, USER, LIST, canonical, decode, identifier, require, resources

PROVIDER = 'urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig'


class DirectoryClient(ScimClient):
    async def get_json(self, path, params=None):
        try:
            async with asyncio.timeout(self.timeout):
                async with self.client.stream('GET', self.base_url + '/' + path, params=params) as response:
                    if response.status_code == 429:
                        raise SyncError('SCIM_RATE_LIMITED', retry_seconds(response.headers.get('retry-after', '')))
                    if response.status_code in (401, 403): raise SyncError('SCIM_AUTH_DENIED')
                    if response.status_code != 200: raise SyncError('SCIM_UNAVAILABLE')
                    value = decode(await body(response, 2 * 1024 * 1024))
                    require(isinstance(value, dict), 'INVALID_SCIM_RESPONSE')
                    return value
        except (httpx.HTTPError, TimeoutError):
            raise SyncError('SCIM_UNAVAILABLE') from None
        except (json.JSONDecodeError, UnicodeError):
            raise SyncError('SCIM_RESPONSE_INVALID') from None

    async def collection(self, kind):
        schema = USER if kind == 'Users' else GROUP
        rows, total, received = [], None, 0
        while total is None or len(rows) < total:
            page = await self.get_json(kind, {'startIndex': len(rows) + 1, 'count': 100,
                'attributes': 'id,externalId,userName,displayName,active,meta' if kind == 'Users'
                else 'id,externalId,displayName,members,meta'})
            received += len(canonical(page).encode())
            require(received <= 16 * 1024 * 1024, 'SCIM_RESPONSE_TOO_LARGE')
            count = page.get('totalResults')
            values = page.get('Resources', [])
            require(isinstance(page.get('schemas'), list) and LIST in page['schemas'] and type(count) is int and 0 <= count <= 4096
                    and isinstance(values, list), 'INVALID_SCIM_LIST')
            require(total is None or count == total, 'SCIM_COLLECTION_CHANGED')
            total = count
            require(type(page.get('startIndex', 1)) is int and page.get('startIndex', 1) == len(rows) + 1
                    and type(page.get('itemsPerPage', len(values))) is int
                    and page.get('itemsPerPage', len(values)) == len(values)
                    and len(rows) + len(values) <= total and (bool(values) or total == 0),
                    'INCOMPLETE_DIRECTORY_SNAPSHOT')
            rows.extend(values)
        require(all(isinstance(r, dict) and isinstance(r.get('schemas'), list) for r in rows), 'INVALID_SCIM_RESOURCE')
        validated = resources({'schemas': [LIST], 'Resources': rows, 'totalResults': total}, schema)
        selected = {}
        for key, value in validated.items():
            name = value.get('displayName') or (value.get('userName') if kind == 'Users' else None)
            require(isinstance(name, str) and 0 < len(name.strip()) <= 120, 'SCIM_NAME_REQUIRED')
            item = dict(id=key, name=name.strip())
            external = value.get('externalId')
            require(external is None or isinstance(external, str) and len(external) <= 512, 'INVALID_EXTERNAL_ID')
            item['external_id'] = external
            meta = value.get('meta', {})
            require(isinstance(meta, dict), 'INVALID_SCIM_META')
            for field in ('version', 'lastModified'):
                v = meta.get(field)
                require(v is None or isinstance(v, str) and len(v) <= 256, 'INVALID_SCIM_META')
                item[field] = v
            if kind == 'Users':
                require(type(value.get('active')) is bool, 'SCIM_ACTIVE_REQUIRED')
                item['active'] = value['active']
            else:
                members = value.get('members', [])  # SCIM permits an omitted empty optional attribute.
                require(isinstance(members, list) and len(members) <= 4096, 'SCIM_COMPLETE_MEMBERS_REQUIRED')
                ids = []
                for member in members:
                    require(isinstance(member, dict) and member.get('type', 'User') == 'User', 'NESTED_GROUP_UNSUPPORTED')
                    ids.append(identifier(member.get('value')))
                require(len(ids) == len(set(ids)), 'DUPLICATE_GROUP_MEMBER')
                item['members'] = sorted(ids)
            selected[key] = item
        return selected

    async def snapshot(self):
        # SCIM pagination is not a consistent snapshot. Bounded reread detects drift;
        # missing known records never imply deletion, even after a matching reread.
        try:
            async with asyncio.timeout(60):
                config = await self.get_json('ServiceProviderConfig')
                require(isinstance(config.get('schemas'), list) and PROVIDER in config['schemas'], 'INVALID_SCIM_PROVIDER_CONFIG')
                capabilities = {}
                for key in ('patch', 'bulk', 'filter', 'changePassword', 'sort', 'etag'):
                    supported = config.get(key, {}).get('supported') if isinstance(config.get(key), dict) else None
                    require(type(supported) is bool, 'INVALID_SCIM_PROVIDER_CONFIG')
                    capabilities[key] = supported
                async def read():
                    users = await self.collection('Users')
                    groups = await self.collection('Groups')
                    require(all(uid in users for g in groups.values() for uid in g['members']), 'UNKNOWN_GROUP_MEMBER')
                    return dict(users=users, groups=groups)
                first = await read()
                require(canonical(first) == canonical(await read()), 'SCIM_COLLECTION_CHANGED')
                return dict(first, capabilities=capabilities)
        except TimeoutError:
            raise SyncError('SCIM_UNAVAILABLE') from None
