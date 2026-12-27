"""Compare configured operators' effective scopes without writing to either source."""
import argparse
import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

from dios_workforce.access import Access, AccessDenied
from dios_workforce.authorization import Authorization, directory_member
from dios_workforce.cli import load
from dios_workforce.external_access import AccessUnavailable, external_scope, resolve, service_settings
from dios_workforce.organization import Organization
from dios_workforce.registry import digest, encoded


def rights(operator):
    access = Access(operator)
    return dict(read='*' if access.departments is None else sorted(access.departments),
                manage='*' if access.manage_hierarchy else sorted(access.write_departments),
                organization=access.manage_hierarchy)


async def compare(config, *, local_only=False):
    cfg = None if local_only else service_settings(config)
    blocked = {}
    path = Path(config['state_dir']) / 'registry.sqlite'
    local, external, bearer = {}, {}, []
    queried = 0
    # Registry initialization and schema checks must never write to the deployment.
    with closing(sqlite3.connect(':memory:')) as snapshot:
        snapshot.row_factory = sqlite3.Row
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as source:
            source.backup(snapshot)
        auth = Authorization(Organization(SimpleNamespace(db=snapshot)))
        for operator in config['operators']:
            if not operator.get('enabled', True):
                continue
            key = operator['id']
            directory = operator.get('directory_binding')
            if directory and not directory_member(auth.db, directory):
                blocked[key] = 'DIRECTORY_BINDING_MISMATCH'
                continue
            if operator.get('token_file'):
                bearer.append(key)
            local[key] = rights(auth.resolve(operator))
            external[key] = dict(read=[], manage=[], organization=False)
            if not config.get('oidc') or not operator.get('oidc_subject'):
                blocked[key] = 'OIDC_REQUIRED'
                continue
            try:
                _, departments = external_scope(auth, operator)
            except AccessDenied as exc:
                blocked[key] = str(exc)
                continue
            if not local_only:
                external[key] = rights(await resolve(cfg, config['oidc']['issuer'], operator, departments))
                queried += 1
        if local_only:
            groups = {g['id']: dict(source=g['source'], active=g['active'], members=sorted(g['member_ids']))
                      for g in auth.groups()}
            bindings = dict(snapshot.execute('SELECT operator,member_id FROM non1_access_bindings'))
            # Retain grant sets even when their directory group has disappeared.
            grants = {key: dict(version=version, grants=json.loads(raw)) for key, version, raw in
                      snapshot.execute('SELECT group_id,version,grants FROM non1_access_grants')}
            return dict(mode='local-only', queried=0, local=local, local_digest=digest(local),
                        groups=groups, bindings=bindings, grant_sets=grants, grants_digest=digest(grants),
                        bearer_disabled=sorted(bearer), blocked=blocked)
    return dict(operators=len(local), queried=queried, local_digest=digest(local), external_digest=digest(external),
                bearer_disabled=sorted(bearer), differences=[
                    dict(operator=k, local=local[k], external=external[k])
                    for k in sorted(local) if local[k] != external[k]])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    parser.add_argument('--local-only', action='store_true',
                        help='Export local grants and effective scopes without contacting the access service.')
    args = parser.parse_args()
    try:
        report = asyncio.run(compare(json.loads(load(args.config, private=True)), local_only=args.local_only))
    except AccessUnavailable:
        parser.error('ACCESS_SERVICE_UNAVAILABLE')
    print(encoded(report))
    if args.local_only:
        raise SystemExit(0)
    if not report['queried']:
        raise SystemExit(2)
    raise SystemExit(int(bool(report['differences'] or report['bearer_disabled'])))
