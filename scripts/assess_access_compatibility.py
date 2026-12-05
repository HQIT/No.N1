"""Isolated #28 contract assessment. No running service or customer data is changed.

Requires an explicit existing di-user-manager checkout. Loads its actual policy and
SCIM reader; does not vendor them. The proposed composition below is probe-only.
"""
import argparse
from contextlib import contextmanager
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError

from fastapi import HTTPException
from dios_workforce.registry import Registry
from dios_workforce.organization import Organization
from dios_workforce.authorization import Authorization
from dios_workforce.access import Access


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--access-repo', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = args.access_repo.resolve()
    base = root / 'services/access-service/src/di_access'
    paths = [base/'authorization/policy.py', base/'infrastructure/directory.py', base/'interfaces/http.py']
    policy = load(paths[0], 'assessed_access_policy')
    directory = load(paths[1], 'assessed_access_directory')
    results = []

    @contextmanager
    def fixture(grants, active=True, affiliations=('a', 'b'), member_in_group=True):
        with TemporaryDirectory(prefix='non1-access-assessment-') as temp:
            r = Registry(Path(temp))
            o = Organization(r)
            for dep in ('a', 'b', 'c'):
                o.save_department(dict(name=dep, parent_id=None, leader_id=None, active=True, expected_version=0), 'probe', new_id=dep)
            m = o.save_member(dict(name='Contract subject', department_id=affiliations[0], memberships=[dict(department_id=d, position='') for d in affiliations], active=True, expected_version=0), 'probe', new_id='member')
            a = Authorization(o)
            group = a.save_group(dict(name='Contract group', member_ids=[m['id']] if member_in_group else [], active=True, expected_version=0), 'probe')
            a.grant(group['id'], dict(grants=grants, expected_version=0), 'probe')
            operator = dict(id='subject', role='reader', account_ids=[])
            a.bind('subject', dict(member_id=m['id'], expected_version=0), 'admin', dict(operators=[operator]))
            if not active:
                with r.db: r.db.execute('UPDATE non1_members SET active=0 WHERE id=?', (m['id'],))
            try: yield a, operator, group
            finally: r.close()

    def external_grants(grants):
        result = []
        for grant in grants:
            role = grant['role']
            permissions = ['non1.read'] + (['non1.manage'] if role != 'reader' else [])
            if role == 'organization_admin': permissions += ['non1.organization.manage']
            for dep in grant['department_ids'] or ['*']:
                result.append(dict(role_id=role, scope_type='*' if dep == '*' else 'department', scope_id=dep, permissions=permissions))
        return result

    def compare(name, grants, department, write, expected, raw_expected=None, *, active=True, affiliations=('a','b'), member_in_group=True, external=None):
        with fixture(grants, active, affiliations, member_in_group) as (a, operator, _):
            access = Access(a.resolve(operator), write=write)
            local = access.can_manage(department) if write else access.allows(department)
            rows = external_grants(grants) if external is None else external
            permission = 'non1.manage' if write else 'non1.read'
            raw = policy.decide(rows, permission, dict(type='department', id=department))['allowed']
            # Business preconditions remain in No.N+1; service owns grant decisions.
            # Local group membership here illustrates required source reconciliation,
            # not a second production grant store or implemented remote adapter.
            live_member = a.o.get('members', 'member')['active']
            current_departments = {m['department_id'] for m in a.o.memberships('member') if a.o.get('departments', m['department_id'])['active']}
            global_grant = policy.decide(rows, 'non1.organization.manage', dict(type='organization', id='enterprise'))['allowed']
            composed = bool(raw and live_member and member_in_group and (global_grant or department in current_departments))
            assert local is expected, (name, 'local', local)
            assert raw is (expected if raw_expected is None else raw_expected), (name, 'raw', raw)
            assert composed is expected, (name, 'composed', composed)
            results.append(dict(case=name, local=local, service_policy=raw, proposed_composition=composed, expected=expected, passed=True))

    mixed = [dict(role='department_admin', department_ids=['a']), dict(role='reader', department_ids=['b'])]
    compare('manage-own-department', mixed, 'a', True, True)
    compare('reader-cannot-write-other-scope', mixed, 'b', True, False)
    compare('read-secondary-department', mixed, 'b', False, True)
    compare('cross-department-denied', mixed, 'c', False, False)
    compare('no-grants-default-deny', [], 'a', False, False)
    compare('revoked-grants-denied', [], 'a', True, False, external=[])
    compare('removed-affiliation-requires-app-check', mixed, 'a', True, False, True, affiliations=('b',))
    compare('disabled-member-requires-app-check', mixed, 'a', True, False, True, active=False)
    compare('stale-group-membership-requires-source-reconciliation', mixed, 'a', True, False, True, member_in_group=False)
    compare('explicit-organization-admin', [dict(role='organization_admin', department_ids=[])], 'c', True, True)
    capability = policy.decide(external_grants(mixed), 'non1.manage', dict(type='department', id='b'))
    assert 'non1.manage' in capability['capabilities'] and not capability['allowed']
    results.append(dict(case='global-capabilities-are-not-resource-permission', passed=True, allowed=capability['allowed']))

    issuer = 'https://identity.example.invalid'
    config = {issuer: dict(url='https://directory.example.invalid/scim/v2', token='probe-only', subjectAttribute='externalId')}
    def directory_case(name, response, expected=None, error=None, settings=config, failure=None):
        with patch.dict(os.environ, {'ACCESS_DIRECTORY_PROVIDERS_JSON': json.dumps(settings)}):
            with patch.object(directory.urllib.request, 'urlopen', side_effect=failure, return_value=io.BytesIO(json.dumps(response).encode())):
                try:
                    observed = directory.memberships(issuer, 'u1')
                    assert error is None and observed == expected, (name, observed)
                except HTTPException as exc:
                    assert exc.status_code == 503 and exc.detail == error, (name, exc.detail)
                    observed = dict(status=503, reason=exc.detail)
        results.append(dict(case=name, observed=observed, passed=True))
    user = dict(externalId='u1', active=True, groups=[dict(value='g1')])
    listing = lambda value: dict(totalResults=1, Resources=[value])
    directory_case('scim-current-group', listing(user), ['g1'])
    directory_case('scim-inactive-user', listing(dict(user, active=False)), [])
    directory_case('scim-membership-revoked', listing(dict(user, groups=[])), [])
    directory_case('scim-ambiguous-identity', dict(totalResults=2, Resources=[user,user]), error='DIRECTORY_UNAVAILABLE')
    directory_case('scim-network-failure', {}, error='DIRECTORY_UNAVAILABLE', failure=URLError('probe offline'))
    directory_case('scim-unconfigured', {}, error='DIRECTORY_NOT_CONFIGURED', settings={})
    directory_case('scim-invalid-group-format', listing(dict(user, groups=['g1'])), error='DIRECTORY_UNAVAILABLE')

    report = dict(mode='isolated-contract-assessment', application_version=importlib.metadata.version('dios-workforce-registry'),
        access_commit=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip(),
        source_sha256={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        scope='Actual No.N+1 SQLite policy and access-service policy/SCIM reader; synthetic grants and intercepted directory transport; proposed composition only.',
        excluded=['remote service timeout and malformed response handling','PostgreSQL integration','deployed HTTP authentication','production migration','remote adapter implementation'],
        results=results, passed=len(results))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(passed=len(results),output=str(args.output))))

if __name__ == '__main__': main()
