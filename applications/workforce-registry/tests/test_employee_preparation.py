import unittest
import test_organization_setup as fixtures
from unittest.mock import patch
from dios_workforce.cli import Client


class EmployeePreparationTests(unittest.IsolatedAsyncioTestCase):
    asyncTearDown = fixtures.OrganizationSetupTests.asyncTearDown

    async def asyncSetUp(self):
        await fixtures.OrganizationSetupTests.asyncSetUp(self)
        self.assertEqual(self.config['accounts'], {})
        await self.request('/organization', dict(name='Enterprise', expected_version=0), method='PUT')

    async def request(self, path, body=None, method='POST', expected=200, actor='admin'):
        return await fixtures.OrganizationSetupTests.request(
            self, 'GET' if body is None else method, path, body, actor=actor, status=expected
        )

    async def draft(self,key='prepared',department=None):
        return await self.request('/employee-drafts',dict(key=key,name='Knowledge assistant',role='Knowledge consultant',responsibilities='Answer from authorized documents with citations',department_id=department,expected_outputs=['Cited answer'],prerequisites=['Authorized knowledge']))

    async def test_preparation_delete_restore_and_reader_denial(self):
        body=dict(key='prep',name='Assistant',role='Support',responsibilities='Help')
        d=await self.request('/employee-drafts',body)
        await self.request('/employee-drafts/'+d['id'],dict(expected_version=1),method='DELETE',actor='reader',expected=403)
        deleted=await self.request('/employee-drafts/'+d['id'],dict(expected_version=1),method='DELETE')
        await self.request('/employee-drafts',dict(body,expected_version=2,name='Changed'),expected=409)
        restored=await self.request('/employee-drafts/'+d['id']+'/restore',dict(expected_version=deleted['version']))
        self.assertEqual(restored['state'],'preparing')
        await self.request('/employee-drafts',dict(body,name='Changed',expected_version=restored['version']))

    async def test_preparation_is_durable_idempotent_and_cannot_execute(self):
        with patch.object(Client,'identity',side_effect=AssertionError('no runtime for preparation')):
            draft=await self.draft();self.assertEqual((await self.draft())['id'],draft['id'])
        state=await self.request('/state');self.assertEqual(len(state['employee_drafts']),1);self.assertEqual(state['employees'],[])
        with patch.object(Client,'submit',side_effect=AssertionError('unbound execution')):
            for action in ('trial','submit'):
                await self.request('/employees/'+draft['id']+'/'+action,dict(key='denied',goal='deny',work_type='review',sample='first-item'),expected=409)
            await self.request('/employees/'+draft['id']+'/publish',dict(expected_version=1),expected=409)
        self.assertEqual((await self.request('/state'))['employee_drafts'][0]['expected_outputs'],['Cited answer'])
        await self.request('/employee-drafts',dict(key='prepared',name='Changed',role='Role',responsibilities='Changed'),expected=409)

    async def test_preparation_scope_and_reader_permissions(self):
        a=await self.request('/departments',dict(name='A'));b=await self.request('/departments',dict(name='B'))
        org=await self.draft('org');local=await self.draft('local',a['id']);foreign=await self.draft('foreign',b['id'])
        self.config['operators'][0]['department_ids']=[a['id']]
        self.assertEqual([d['id'] for d in (await self.request('/state'))['employee_drafts']],[local['id']])
        for key,dep in [('org',a['id']),('foreign',a['id']),('new',None),('new-foreign',b['id'])]:
            await self.request('/employee-drafts',dict(key=key,name='Denied',role='Role',responsibilities='Denied',department_id=dep,expected_version=1),expected=403)
        await self.request('/employee-drafts',dict(key='reader',name='Denied',role='Role',responsibilities='Denied'),actor='reader',expected=403)
