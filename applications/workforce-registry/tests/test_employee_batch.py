import unittest
from unittest.mock import patch
import test_job_assignment as fixtures


class EmployeeBatchTests(unittest.IsolatedAsyncioTestCase):
    account_ids = 'abcde'
    asyncSetUp = fixtures.JobAssignmentTests.asyncSetUp
    asyncTearDown = fixtures.JobAssignmentTests.asyncTearDown
    request = fixtures.JobAssignmentTests.request
    job = fixtures.JobAssignmentTests.job
    department = fixtures.JobAssignmentTests.department

    async def test_creation_requires_department_owner_and_allocated_identity(self):
        da=await self.request('/departments',dict(name='A'));db=await self.request('/departments',dict(name='B'))
        ma=await self.request('/members',dict(name='A owner',department_id=da['id']))
        mb=await self.request('/members',dict(name='B owner',department_id=db['id']))
        operator=self.config['operators'][0];operator.update(department_ids=[da['id']],account_ids=['a'])
        body=dict(key='new',name='Scoped assistant',department_id=da['id'],owner_id=ma['id'],template='assistant',account='a')
        for change in (dict(department_id=db['id']),dict(owner_id=mb['id']),dict(account='b')):
            await self.request('/employees',dict(body,**change),expected=403)
        self.assertEqual((await self.request('/state'))['accounts'],['a'])
        employee=await self.request('/employees',body)
        self.assertEqual((await self.request('/employees',body))['id'],employee['id'])
        self.assertEqual((await self.request('/state'))['accounts'],[])

    async def test_batch_partial_failure_retries_identity_without_duplicates(self):
        d=await self.request('/departments',dict(name='Engineering'))
        body=dict(key='batch',name='Java developer',department_id=d['id'],template='assistant',accounts=['a','b'])
        with patch.object(self.runtimes['b'], 'identity', side_effect=TimeoutError):
            result = await self.request('/employee-batches', body)
        self.assertEqual([x['ok'] for x in result['items']],[True,False])
        retried=await self.request('/employee-batches',body)
        self.assertTrue(all(x['ok'] for x in retried['items']));self.assertEqual(retried['items'][0]['employee_id'],result['items'][0]['employee_id'])
        self.assertEqual(len((await self.request('/state'))['employees']),2)
        await self.request('/employee-batches',dict(body,name='Changed'),expected=409)
        await self.request('/employee-batches',dict(body,key='dups',accounts=['a','a']),expected=409)

    async def test_one_job_five_employees_independent_identities_and_pinned_batch(self):
        job = await self.job()
        dept = await self.department()
        t=await self.request('/job-templates/assistant/job',dict(job_id=job['id'],expected_version=0),method='PUT')
        body=dict(key='five',name='Java developer',job_id=job['id'],template='assistant',template_version=t['version'],department_id=dept['id'],accounts=list('abcde'))
        result=await self.request('/employee-batches',body);self.assertTrue(all(x['ok'] for x in result['items']),result)
        self.assertEqual(await self.request('/employee-batches',body),result)
        state=await self.request('/state');employees=state['employees']
        self.assertEqual(len(employees),5);self.assertEqual(len({e['principal'] for e in employees}),5)
        self.assertEqual({e['definition']['job_id'] for e in employees},{job['id']})
        self.assertEqual({e['state'] for e in employees},{'draft'})
        detail=await self.request('/job-templates/assistant')
        await self.request('/job-templates/assistant',dict(definition=dict(detail['definition'],responsibilities='Updated template'),expected_version=detail['version']),method='PUT')
        await self.request('/employee-batches',body,expected=409)
        self.assertEqual((await self.request('/state'))['employees'],employees)
