"""Project export for an explicitly configured employee and department."""
import json
import os

import httpx

from .registry import check


async def request(employee, department, **body):
    from .cli import load
    path = os.environ.get('NON1_LIBRARY_READER')
    if not path and body['op'] == 'list':
        return {'items': []}
    check(path, 'LIBRARY_UNAVAILABLE')
    grant = json.loads(load(path, private=True))
    allowed = employee == grant['employee'] and department == grant['department']
    if not allowed and body['op'] == 'list':
        return {'items': []}
    check(allowed, 'LIBRARY_SCOPE_DENIED')
    url = httpx.URL(grant['endpoint'])
    check(url.scheme == 'https' or url.scheme == 'http' and url.host in ('127.0.0.1','::1'),
          'LIBRARY_UNAVAILABLE')
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=8) as client:
            res = await client.post(url, json=body, headers={'Authorization':'Bearer '+grant['token']})
            check(res.status_code == 200, 'LIBRARY_VIEW_CHANGED')
            return res.json()
    except (httpx.HTTPError, ValueError):
        check(False, 'LIBRARY_UNAVAILABLE')
