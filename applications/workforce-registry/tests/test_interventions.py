import hashlib
import json
import time
import unittest
from dataclasses import replace
import test_workitems as fixtures
from dios_workforce.interventions import Interventions
from dios_workforce.registry import Registry, RegistryError
from dios_workforce.workitems import WorkItems


class InterventionTests(unittest.IsolatedAsyncioTestCase):
    setUp=fixtures.WorkItemTests.setUp
    tearDown=fixtures.WorkItemTests.tearDown
    prepare=fixtures.WorkItemTests.prepare

    async def test_lost_cancel_response_restart_and_handback_fence(self):
        await self.prepare();row=await self.work.dispatch('request',self.client,expected_version=2)
        control=Interventions(self.work);run=dict(id=row['run_id'],state='running',version=3,cancel_requested=False)
        async def get(_):return dict(run)
        async def cancel(*args,**kwargs):run['cancel_requested']=True;raise TimeoutError()
        self.reviewer.get=get;self.client.cancel=cancel
        with self.assertRaises(TimeoutError):await control.takeover('request',self.reviewer,self.client,'人工检查','take-one',expected_version=3)
        self.assertEqual(self.work.get('request')['state'],'takeover_pending')
        self.registry.close();self.registry=Registry(self.path);self.work=WorkItems(self.registry);control=Interventions(self.work)
        row=await control.takeover('request',self.reviewer,self.client,'人工检查','take-one',expected_version=3)
        self.assertEqual(row['state'],'takeover_pending')
        with self.assertRaisesRegex(RegistryError,'TAKEOVER_NOT_SETTLED'):
            await control.handback('request',self.reviewer,self.client,'new','fixed','back',expected_version=4)
        with self.assertRaisesRegex(RegistryError,'NOT_DISPATCHABLE'):
            await self.work.dispatch('request',self.client,expected_version=4)
        with self.assertRaisesRegex(RegistryError,'TAKEOVER_CONFLICT'):
            await control.takeover('request',self.reviewer,self.client,'different','take-one',expected_version=3)
        run['state']='cancelled'
        row=await control.reconcile('request',self.reviewer,self.client,expected_version=4)
        self.assertEqual(row['state'],'human_owned');self.assertIsNone(row['decision'])
        row=await control.handback('request',self.reviewer,self.client,'new','已排查','back',expected_version=5)
        self.assertEqual(row['round_number'],2)
        self.assertEqual(await control.handback('request',self.reviewer,self.client,'new','已排查','back',expected_version=5),row)
        self.assertEqual(len(self.work.history('request')['rounds']),2)
        self.assertEqual(self.work.history('request')['takeovers'][0]['status'],'handed_back')

    async def test_stale_identity_rejected_before_cancel(self):
        await self.prepare();row=await self.work.dispatch('request',self.client,expected_version=2)
        cancels=[]
        async def get(run):return dict(id=run,state='running',version=3,cancel_requested=False)
        async def cancel(run,**kwargs):cancels.append(run);return dict(id=run,state='cancelled')
        self.reviewer.get=get;self.client.cancel=cancel;self.client.owner['actor']='actor:stale'
        with self.assertRaisesRegex(RegistryError,'EMPLOYEE_IDENTITY_MISMATCH'):
            await Interventions(self.work).takeover('request',self.reviewer,self.client,'人工检查','take-one',expected_version=3)
        self.assertEqual(cancels,[])
        self.assertEqual(self.work.get('request'),dict(row,state='takeover_pending',version=4))

    async def test_approval_sync_failure_partial_and_stale_data_preserve_history(self):
        await self.prepare();row=await self.work.dispatch('request',self.client,expected_version=2);control=Interventions(self.work)
        item=dict(id='call-1',run_id=row['run_id'],attempt_id='attempt',session_id='session',tool_id='search',
            arguments_digest='digest',state='awaiting_approval',version=2,approval_state='pending',approver=None,
            approval_reason='',expires_at=time.time()+100,expired=False,reason=None)
        async def page(_):return {'items':[dict(item)],'at_limit':True}
        self.reviewer.tools=page
        first=await control.sync_approvals('request',self.reviewer,expected_version=3)
        self.assertTrue(first['approval_observations'][0]['partial'])
        await control.sync_approvals('request',self.reviewer,expected_version=3)
        self.assertEqual(sum(e['kind']=='approval_observed' for e in self.work.history('request')['events']),1)
        item['version']=1
        with self.assertRaisesRegex(RegistryError,'STALE_APPROVAL_OBSERVATION'):
            await control.sync_approvals('request',self.reviewer,expected_version=3)
        history=control.history('request');self.assertEqual(history['approvals'][0]['version'],2)
        self.assertEqual(history['approval_observations'][0]['state'],'unavailable')
        item['version']=3;item['run_id']='another-run'
        with self.assertRaisesRegex(RegistryError,'APPROVAL_RUN_MISMATCH'):
            await control.sync_approvals('request',self.reviewer,expected_version=3)
        self.assertEqual(self.work.get('request'),row)
