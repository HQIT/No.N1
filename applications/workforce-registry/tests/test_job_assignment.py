import unittest
import httpx
import test_registry
import test_organization_setup as fixtures
from dios_workforce.service import create_app


class JobAssignmentTests(unittest.IsolatedAsyncioTestCase):
    account_ids = 'a'
    asyncTearDown = fixtures.OrganizationSetupTests.asyncTearDown

    async def asyncSetUp(self):
        await fixtures.OrganizationSetupTests.asyncSetUp(self)
        await self.client.aclose()
        self.config.update(organization='Enterprise', templates={'assistant': test_registry.sample()},
                           accounts={key: {'key': key} for key in self.account_ids})
        self.runtimes = {key: test_registry.Client() for key in self.account_ids}
        for key, runtime in self.runtimes.items():
            runtime.owner.update(id='agent-' + key, subject='subject:' + key, actor='actor:' + key)
        app = create_app(self.config, client_factory=lambda account: self.runtimes[account['key']])
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test')

    async def request(self, path, body=None, method='POST', expected=200, actor='admin'):
        return await fixtures.OrganizationSetupTests.request(
            self, 'GET' if body is None else method, path, body, actor=actor, status=expected
        )

    async def job(self):
        return await self.request('/jobs', dict(name='Java developer', responsibilities='Develop Java services', requirements='Java experience'))

    async def department(self):
        return await self.request('/departments', dict(name='Engineering'))

    async def test_template_assignment_version_mismatch_and_employee_snapshot(self):
        job=await self.job();dept=await self.department()
        t=await self.request('/job-templates/assistant/job',dict(job_id=job['id'],expected_version=0),method='PUT')
        body=dict(key='employee-a',name='Alice',department_id=dept['id'],template='assistant',template_version=t['version'],job_id=job['id'],account='a')
        await self.request('/employees',dict(body,job_id=None),expected=409)
        await self.request('/employees',dict(body,template_version='stale'),expected=409)
        e=await self.request('/employees',body)
        state=await self.request('/state');original=state['employees'][0]
        self.assertEqual(original['definition']['job_id'],job['id'])
        updated=await self.request('/job-templates/assistant/job',dict(job_id=None,expected_version=1),method='PUT')
        self.assertNotEqual(updated['version'],t['version'])
        await self.request('/job-templates/assistant/job',dict(job_id=job['id'],expected_version=1),method='PUT',expected=409)
        state=await self.request('/state');self.assertEqual(state['employees'][0],original)
        await self.request('/jobs/'+job['id'],dict(name='Renamed job',responsibilities='New shared duties',expected_version=1),method='PUT')
        self.assertEqual((await self.request('/state'))['employees'][0],original)
        edited=await self.request('/employees/'+e['id'],dict(name='Alice II',role='Employee description',responsibilities='Individual duties',job_id=None,expected_version=e['version']),method='PUT')
        self.assertEqual(edited['draft'],2)
        from dios_workforce.registry import Registry
        r=Registry(self.config['state_dir'])
        try:
            self.assertEqual(r.revision(e['id'],1)['job_id'],job['id'])
            self.assertIsNone(r.revision(e['id'],2)['job_id'])
        finally:r.close()

    async def test_retired_job_rejects_new_assignment_keeps_existing(self):
        job=await self.job()
        body=dict(key='prepared',name='Alice',job_id=job['id'],role='Legacy description',responsibilities='Code')
        draft=await self.request('/employee-drafts',body)
        await self.request('/jobs/'+job['id'],dict(name=job['name'],responsibilities=job['responsibilities'],active=False,expected_version=1),method='PUT')
        await self.request('/employee-drafts',dict(body,expected_version=draft['version'],name='Alice II'))
        self.assertEqual((await self.request('/employee-drafts',dict(body,key='new'),expected=409))['error'],'JOB_INACTIVE')
        await self.request('/employee-drafts',dict(body,key='unknown',job_id='job-missing'),expected=409)
        await self.request('/job-templates/assistant/job',dict(job_id=job['id'],expected_version=0),method='PUT',expected=409)
        self.assertEqual(len((await self.request('/state'))['employee_drafts']),1)
        legacy=dict(body,expected_version=2);legacy.pop('job_id')
        saved=await self.request('/employee-drafts',legacy)
        self.assertEqual(saved['job_id'],job['id'])

    async def test_legacy_descriptions_do_not_create_jobs_and_prepare_then_bind(self):
        dept=await self.department()
        legacy=await self.request('/employee-drafts',dict(key='legacy',name='Alice',role='Java developer',responsibilities='Review',department_id=dept['id']))
        state=await self.request('/state');self.assertEqual(state['jobs'],[])
        job=await self.job()
        value={k:legacy[k] for k in ('key','name','role','responsibilities','department_id','expected_outputs','prerequisites')}
        assigned=await self.request('/employee-drafts',dict(value,job_id=job['id'],expected_version=legacy['version']))
        e=await self.request('/employees',dict(key='legacy',name='Alice',department_id=dept['id'],draft_version=assigned['version'],template='assistant',account='a'))
        state=await self.request('/state');self.assertEqual(state['employee_drafts'],[])
        self.assertEqual(state['employees'][0]['definition']['job_id'],job['id'])
        self.assertEqual(state['employees'][0]['id'],e['id']);self.assertEqual(e['id'],legacy['id'])

    async def test_new_template_validation_permissions_and_creation(self):
        old=await self.request('/job-templates/assistant');body=dict(id='java-review',definition=dict(old['definition'],name='Java reviewer'),expected_version=None)
        await self.request('/job-templates',body,actor='reader',expected=403)
        self.config['operators'][0]['department_ids']=[]
        await self.request('/job-templates',body,expected=403)
        self.config['operators'][0].pop('department_ids')
        created=await self.request('/job-templates',body)
        self.assertEqual(await self.request('/job-templates',body),created)
        self.assertEqual(created['revision'],1)
        for delta in [dict(bindings={}),dict(capability_refs=['bad ref']),dict(bindings={'review':dict(profile_id='review',profile_digest='bad',requires={})}),dict(bindings={'review':dict(profile_id='review',profile_digest='a'*64,requires={'x':'invalid spec'})})]:
            await self.request('/job-templates/java-review',dict(definition=dict(body['definition'],**delta),expected_version=created['version']),method='PUT',expected=409)
        await self.request('/job-templates/java-review',dict(definition=body['definition'],expected_version=created['version']),method='PUT',actor='reader',expected=403)
        read=await self.request('/job-templates/java-review',actor='reader');self.assertEqual(read['revision'],1)
        dept=await self.request('/departments',dict(name='Engineering'))
        await self.request('/employees',dict(key='new',name='Java 1',department_id=dept['id'],template='java-review',account='a',template_version=created['version']))
        self.assertEqual((await self.request('/state'))['employees'][0]['state'],'draft')
