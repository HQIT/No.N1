import json
import subprocess
import sys
import unittest
import test_registry as fixtures
from dios_workforce.registry import Registry, RegistryError
from dios_workforce.workitems import WorkItems


class WorkItemTests(unittest.IsolatedAsyncioTestCase):
    setUp=fixtures.RegistryTests.setUp
    tearDown=fixtures.RegistryTests.tearDown

    async def prepare(self):
        await self.registry.publish('employee',self.client,expected_version=1)
        self.reviewer=fixtures.Client();self.reviewer.owner=dict(fixtures.IDENTITY,id='human',subject='human:reviewer',actor='human:reviewer')
        self.work=WorkItems(self.registry)
        await self.work.create('request','工作项','review','first-item','目标',self.reviewer)
        self.work.bind('request','employee',expected_version=1)

    async def test_duplicate_create_dispatch_recovery_and_process_restart(self):
        await self.prepare()
        self.client.fail=True
        with self.assertRaises(TimeoutError):await self.work.dispatch('request',self.client,expected_version=2)
        self.assertEqual(self.work.get('request')['state'],'dispatching')
        self.registry.close();self.registry=Registry(self.path);self.work=WorkItems(self.registry)
        value=await self.work.dispatch('request',self.client,expected_version=2)
        self.assertEqual(value['state'],'running');self.assertEqual(len(self.client.runs),1)
        replay=await self.work.create('request','工作项','review','first-item','目标',self.reviewer)
        self.assertEqual(replay,value)
        with self.assertRaisesRegex(RegistryError,'IDEMPOTENCY_CONFLICT'):
            await self.work.create('request','不同','review','first-item','目标',self.reviewer)
        self.registry.close()
        try:
            result=subprocess.run([sys.executable,'-m','dios_workforce.work_cli','--state-dir',str(self.path),
                'show','--id','request'],capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(result.stdout)['work_item']['run_id'],value['run_id'])
        finally:self.registry=Registry(self.path)

    async def test_bound_publication_cannot_silently_change(self):
        await self.prepare()
        self.registry.revise('employee','assistant',1,{'name':'新版'},expected_version=2)
        await self.registry.publish('employee',self.client,expected_version=3)
        with self.assertRaisesRegex(RegistryError,'EMPLOYEE_PUBLICATION_CHANGED'):
            await self.work.dispatch('request',self.client,expected_version=2)
        self.assertEqual(self.client.requests,[])

    async def test_stale_identity_rejected_before_dispatch(self):
        await self.prepare();before=self.work.history('request')
        self.client.owner['actor']='actor:stale'
        with self.assertRaisesRegex(RegistryError,'EMPLOYEE_IDENTITY_MISMATCH'):
            await self.work.dispatch('request',self.client,expected_version=2)
        self.assertEqual(self.work.history('request'),before)
        self.assertEqual(self.client.requests,[])

    async def test_revision_update_preserves_earlier_run_and_revision(self):
        await self.prepare();first=await self.work.dispatch('request',self.client,expected_version=2)
        self.registry.revise('employee','assistant',1,{'name':'新版'},expected_version=2)
        await self.registry.publish('employee',self.client,expected_version=3)
        await self.work.create('second','工作项','review','first-item','目标',self.reviewer)
        self.work.bind('second','employee',expected_version=1)
        second=await self.work.dispatch('second',self.client,expected_version=2)
        self.assertEqual(self.work.get('request'),first)
        self.assertEqual((first['employee_revision'],second['employee_revision']),(1,2))
        self.assertEqual([(t['revision'],t['run_id']) for t in self.registry.history('employee')['tasks']],
            [(1,first['run_id']),(2,second['run_id'])])
        self.assertNotEqual(first['run_id'],second['run_id'])

    async def test_timeout_and_invalid_result_keep_pending_business_state(self):
        await self.prepare();value=await self.work.dispatch('request',self.client,expected_version=2)
        async def timed_out(run):raise TimeoutError()
        self.reviewer.get=timed_out
        with self.assertRaises(TimeoutError):await self.work.observe('request',self.reviewer,expected_version=value['version'])
        self.assertEqual(self.work.get('request'),value)
        async def result(run):return {'id':run,'state':'succeeded','artifacts':[]}
        self.reviewer.get=result
        with self.assertRaisesRegex(RegistryError,'EVIDENCE_REQUIRED'):
            await self.work.observe('request',self.reviewer,expected_version=value['version'])
        self.assertIsNone(self.work.get('request')['decision'])
        async def failed(run):return {'id':run,'state':'failed','artifacts':[]}
        self.reviewer.get=failed
        failed_item=await self.work.observe('request',self.reviewer,expected_version=value['version'])
        self.assertEqual(failed_item['state'],'execution_failed')
        with self.assertRaisesRegex(RegistryError,'NOT_READY_FOR_CONFIRMATION'):
            await self.work.confirm('request',self.reviewer,'accept','同意',expected_version=failed_item['version'])
