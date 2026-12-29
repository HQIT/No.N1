import json
import unittest
from dios_workforce.registry import Registry
from dios_workforce.organization import Organization
from dios_workforce.directory import Directory
import test_work_api as fixtures

class AuthorizationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.WorkApiTests.asyncSetUp
    asyncTearDown=fixtures.WorkApiTests.asyncTearDown
    req=fixtures.WorkApiTests.req

    async def member(self,name='成员',both=True):
        return await self.req('POST','/members',dict(name=name,department_id=self.other,memberships=[dict(department_id=d) for d in ([self.other,self.dep] if both else [self.other])]))
    async def group(self,member,grants):
        g=await self.req('POST','/authorization/groups',dict(name='支持组',member_ids=[member['id']]))
        return await self.req('PUT','/authorization/groups/'+g['id']+'/grants',dict(expected_version=0,grants=grants))
    async def bind(self,member,operator='reader'):
        return await self.req('PUT','/authorization/operators/'+operator+'/member',dict(expected_version=0,member_id=member['id']))

    async def test_missing_task_owner_does_not_authorize_assignment(self):
        from dios_workforce.access import AccessDenied
        from dios_workforce.semantic_scope import participants

        r = Registry(self.path/'state')
        try:
            resolve = participants(Organization(r), [{'id': 'former', 'enabled': False}])
            for key in ('former', 'unknown'):
                self.assertIsNone(resolve(key, optional=True))
                with self.assertRaises(AccessDenied):
                    resolve(key)
        finally:
            r.db.close()

    async def test_job_assignment_preserves_identity_and_does_not_grant_access(self):
        m=await self.member();job=await self.req('POST','/jobs',dict(name='程序员',responsibilities='开发'))
        body=dict(expected_version=m['version'],assignments=[dict(department_id=self.dep,job_id=job['id'])])
        updated=await self.req('PUT','/members/'+m['id']+'/jobs',body)
        self.assertEqual(updated['id'],m['id']);self.assertEqual(updated['memberships'][1]['job_id'],job['id'])
        await self.req('PUT','/members/'+m['id']+'/jobs',body,status=409)
        await self.req('PUT','/jobs/'+job['id'],dict(name='程序员',responsibilities='开发',active=False,expected_version=1))
        await self.req('PUT','/members/'+m['id']+'/jobs',dict(body,expected_version=updated['version']))
        other=await self.member('第二人')
        await self.req('PUT','/members/'+other['id']+'/jobs',dict(body,expected_version=other['version']),status=409)
        await self.req('PUT','/members/'+m['id']+'/jobs',dict(body,expected_version=3),who='scoped',status=403)
        state=await self.req('GET','/state',who='reader');self.assertEqual(state['role'],'reader')
        self.assertEqual(self.runtime.runs,{})

    async def test_mixed_roles_keep_operation_and_department_paired(self):
        m=await self.member();await self.group(m,[dict(role='department_admin',department_ids=[self.other]),dict(role='reader',department_ids=[self.dep])]);await self.bind(m)
        state=await self.req('GET','/state',who='reader')
        self.assertEqual(set(state['access']['department_ids']),{self.dep,self.other});self.assertEqual(state['access']['write_department_ids'],[self.other])
        self.assertFalse(state['access']['manage_hierarchy']);self.assertFalse(state['employees'][0]['can_manage'])
        await self.req('POST','/members',dict(name='允许',department_id=self.other),who='reader')
        await self.req('POST','/members',dict(name='禁止',department_id=self.dep),who='reader',status=403)
        await self.req('POST','/employees/employee/disable',dict(expected_version=2),who='reader',status=403)
        await self.req('PUT','/members/'+m['id']+'/jobs',dict(expected_version=m['version'],assignments=[]),who='reader',status=403)
        await self.req('GET','/authorization',who='reader',status=403)
        self.assertEqual(len(state['access']['sources']),2)

    async def test_binding_default_deny_group_revocation_and_unlink_never_restore_config(self):
        m=await self.member();await self.bind(m,'scoped')
        await self.req('GET','/state',who='scoped',status=403)
        g=await self.group(m,[dict(role='reader',department_ids=[self.other])])
        state=await self.req('GET','/state',who='scoped');self.assertEqual(state['role'],'reader')
        await self.req('POST','/members',dict(name='禁止',department_id=self.other),who='scoped',status=403)
        await self.req('PUT','/authorization/groups/'+g['id'],dict(name=g['name'],member_ids=[],active=True,expected_version=g['version']))
        await self.req('GET','/state',who='scoped',status=403)
        await self.req('PUT','/authorization/operators/scoped/member',dict(member_id=None,expected_version=1))
        await self.req('GET','/state',who='scoped',status=403)
        await self.req('PUT','/authorization/operators/admin/member',dict(member_id=m['id'],expected_version=0),status=409)

    async def test_membership_removal_recomputes_role_scope_without_runtime_grant(self):
        m=await self.member();await self.group(m,[dict(role='department_admin',department_ids=[self.dep]),dict(role='reader',department_ids=[self.other])]);await self.bind(m)
        await self.req('PUT','/members/'+m['id'],dict(name=m['name'],department_id=self.other,memberships=[dict(department_id=self.other)],expected_version=m['version']))
        state=await self.req('GET','/state',who='reader');self.assertEqual(state['role'],'reader');self.assertEqual(state['access']['department_ids'],[self.other])
        self.assertEqual(state['accounts'],[]);self.assertEqual(self.runtime.runs,{})
        await self.req('PUT','/members/'+m['id'],dict(name=m['name'],department_id=self.other,active=False,expected_version=2))
        await self.req('GET','/state',who='reader',status=403)

    async def test_scim_group_reuse_is_read_only_and_source_membership_change_revokes(self):
        m=await self.member();r=Registry(self.path/'state');o=Organization(r);Directory(o)
        with r.db:
            r.db.execute('INSERT INTO non1_directory_ownership VALUES (?,?,?,?)',(m['id'],'hr','users','u1'))
            r.db.execute('INSERT INTO non1_directory_resources VALUES (?,?,?,?)',('hr','groups','g/1',json.dumps(dict(name='目录用户组',members=['u1']))))
        r.close()
        data=await self.req('GET','/authorization');g=next(g for g in data['groups'] if g['source']=='hr')
        self.assertEqual(g['member_ids'],[m['id']])
        from dios_workforce.authorization import Authorization
        from dios_workforce.external_access import mapped_group
        from dios_workforce.registry import RegistryError
        local = await self.group(m, [dict(role='reader', department_ids=[self.other])])
        r = Registry(self.path/'state')
        auth = Authorization(Organization(r))
        self.assertEqual(mapped_group(auth, g['id'], 'hr', 'g/1')['id'], g['id'])
        self.assertEqual(mapped_group(auth, local['id'], 'hr', 'g/1')['id'], local['id'])
        with self.assertRaises(RegistryError):
            mapped_group(auth, local['id'], 'other', 'g/1')
        r.close()
        await self.req('PUT','/authorization/groups/'+local['id']+'/grants',dict(expected_version=1,grants=[]))
        await self.req('PUT','/authorization/groups/'+g['id'],dict(name='不能覆盖',member_ids=[],expected_version=0),status=409)
        await self.req('PUT','/authorization/groups/'+g['id']+'/grants',dict(expected_version=0,grants=[dict(role='reader',department_ids=[self.other])]))
        await self.bind(m);await self.req('GET','/state',who='reader')
        r=Registry(self.path/'state')
        with r.db:r.db.execute("UPDATE non1_directory_resources SET payload=? WHERE source='hr' AND kind='groups'",(json.dumps(dict(name='目录用户组',members=[])),))
        with self.assertRaisesRegex(RegistryError, 'ACCESS_GROUP_MEMBERS_MISMATCH'):
            mapped_group(Authorization(Organization(r)), local['id'], 'hr', 'g/1')
        r.close();await self.req('GET','/state',who='reader',status=403)

    async def test_mapping_version_admin_and_scope_validation(self):
        m=await self.member();g=await self.group(m,[dict(role='reader',department_ids=[self.other])])
        payload=dict(expected_version=1,grants=[dict(role='department_admin',department_ids=[self.dep])])
        await self.req('PUT','/authorization/groups/'+g['id']+'/grants',payload,who='scoped',status=403)
        await self.req('PUT','/authorization/groups/'+g['id']+'/grants',dict(payload,expected_version=0),status=409)
        await self.req('PUT','/authorization/groups/'+g['id']+'/grants',dict(expected_version=1,grants=[dict(role='reader',department_ids=[])]),status=409)
        await self.req('PUT','/authorization/groups/'+g['id']+'/grants',dict(expected_version=1,grants=[dict(role='organization_admin',department_ids=[self.other])]),status=409)
        await self.req('GET','/authorization',who='reader',status=403)
        history=(await self.req('GET','/authorization'))['history'];self.assertTrue(any(x['action']=='access.grants.saved' for x in history))

    async def test_single_grant_removal_keeps_others_rejects_stale_restore_and_records_actor(self):
        # Local baseline that an external single-grant DELETE must match (#26).
        keep=dict(role='department_admin',department_ids=[self.other]);drop=dict(role='reader',department_ids=[self.dep])
        m=await self.member();g=await self.group(m,[keep,drop]);await self.bind(m)
        path='/authorization/groups/'+g['id']+'/grants'
        saved=await self.req('PUT',path,dict(expected_version=1,grants=[keep]))
        self.assertEqual(saved['grants'],[keep]);self.assertEqual(saved['grant_version'],2)
        await self.req('PUT',path,dict(expected_version=1,grants=[keep,drop]),status=409)
        state=await self.req('GET','/state',who='reader')
        self.assertEqual(state['access']['department_ids'],[self.other]);self.assertEqual(state['access']['write_department_ids'],[self.other])
        await self.req('POST','/members',dict(name='保留授权',department_id=self.other),who='reader')
        latest=(await self.req('GET','/authorization'))['history'][0]
        self.assertEqual((latest['actor'],latest['action'],latest['resource']),('admin','access.grants.saved',g['id']))
        self.assertEqual(latest['detail'],dict(expected_version=1,grants=[keep]))

    async def test_explicit_organization_admin_and_read_only_work_projection(self):
        m=await self.member();g=await self.group(m,[dict(role='organization_admin',department_ids=[])]);await self.bind(m)
        state=await self.req('GET','/state',who='reader');self.assertTrue(state['access']['manage_hierarchy'])
        await self.req('GET','/authorization',who='reader')
        row=(await self.req('POST','/work-items',dict(key='role-test',title='研发工作',goal='核对资料',department_id=self.dep,work_type='review',sample='first-item',completion='result')))['work_item']
        await self.req('PUT','/authorization/groups/'+g['id']+'/grants',dict(expected_version=1,grants=[dict(role='department_admin',department_ids=[self.other]),dict(role='reader',department_ids=[self.dep])]))
        detail=await self.req('GET','/work-items/'+row['id'],who='reader');self.assertTrue(detail['work_item']['read_only'])
        await self.req('POST','/work-items/'+row['id']+'/assign',dict(expected_version=row['version'],employee='employee'),who='reader',status=403)
        await self.req('PUT','/members/'+m['id'],dict(name=m['name'],department_id=self.other,memberships=[dict(department_id=self.other)],expected_version=m['version']),who='reader',status=403)


class ExternalAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_scoped_decisions_fail_closed(self):
        import httpx
        from dios_workforce.external_access import decision

        allowed = dict(allowed=True, roles=['reader'], permissions=['non1.read'],
                       capabilities=['non1.read', 'non1.manage'], grants=[])
        async def run(response, write=False):
            def transport(request):
                self.assertEqual(request.url.path, '/v1/applications/non1/decisions')
                self.assertEqual(json.loads(request.content), dict(issuer='https://idp.example.test',
                    subject='stable-user-1', scope=dict(type='department', id='A'),
                    permission='non1.manage' if write else 'non1.read'))
                if isinstance(response, Exception):
                    raise response
                return response
            async with httpx.AsyncClient(transport=httpx.MockTransport(transport), base_url='https://access.test') as client:
                return await decision(client, issuer='https://idp.example.test',
                                      subject='stable-user-1', department='A', write=write)

        self.assertTrue(await run(httpx.Response(200, json=allowed)))
        self.assertFalse(await run(httpx.Response(200, json=allowed), write=True))
        for bad in (dict(allowed=False), dict(allowed=True), dict(allowed, allowed=1),
                    dict(allowed, permissions=None), dict(allowed, allowed=False),
                    dict(allowed, grants=[{}]), dict(allowed, roles=[1]), []):
            self.assertFalse(await run(httpx.Response(200, json=bad)))
        for bad in (httpx.Response(503), httpx.Response(200, text='bad'),
                    httpx.ReadTimeout('offline'), httpx.ConnectError('offline')):
            self.assertFalse(await run(bad))
