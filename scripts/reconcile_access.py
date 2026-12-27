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


async def compare(config):
    cfg = service_settings(config)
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
            directory = operator.get('directory_binding')
            if directory and not directory_member(auth.db, directory):
                continue
            key = operator['id']
            if operator.get('token_file'):
                bearer.append(key)
            local[key] = rights(auth.resolve(operator))
            external[key] = dict(read=[], manage=[], organization=False)
            if operator.get('oidc_subject'):
                try:
                    _, departments = external_scope(auth, operator)
                except AccessDenied:
                    continue
                external[key] = rights(await resolve(cfg, config['oidc']['issuer'], operator, departments))
                queried += 1
    return dict(operators=len(local), queried=queried, local_digest=digest(local), external_digest=digest(external),
                bearer_disabled=sorted(bearer), differences=[
                    dict(operator=k, local=local[k], external=external[k])
                    for k in sorted(local) if local[k] != external[k]])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    try:
        report = asyncio.run(compare(json.loads(load(args.config, private=True))))
    except AccessUnavailable:
        parser.error('ACCESS_SERVICE_UNAVAILABLE')
    print(encoded(report))
    if not report['queried']:
        raise SystemExit(2)
    raise SystemExit(int(bool(report['differences'] or report['bearer_disabled'])))
