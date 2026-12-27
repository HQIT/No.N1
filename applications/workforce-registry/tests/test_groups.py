import copy
import hashlib
import json
import secrets
import subprocess
import sys
import unittest
import test_registry as registry_fixtures
import test_workitems as fixtures
from dios_workforce.groups import WorkGroups
from dios_workforce.registry import Registry, RegistryError
from dios_workforce.workitems import WorkItems


class GroupTests(unittest.IsolatedAsyncioTestCase):
    setUp=fixtures.WorkItemTests.setUp
    tearDown=fixtures.WorkItemTests.tearDown
    prepare=fixtures.WorkItemTests.prepare

    async def ready(self):
        await self.prepare();self.groups=WorkGroups(self.work)
        second=registry_fixtures.Client();second.owner=dict(second.owner,id='agent-b',subject='subject:b',actor='actor:b')
        self.second=second
        self.registry.revise('other','assistant',1,{'role':'验证'},expected_version=0,identity=second.owner)
        await self.registry.publish('other',second,expected_version=1)
        await self.work.create('child-b','验证结果','review','first-item','验证',self.reviewer)
        self.work.bind('child-b','other',expected_version=1)
        await self.groups.create('parent','汇总','综合分析',self.reviewer)

    async def test_fixed_children_replay_atomic_failure_and_no_cycles(self):
        await self.ready()
        with self.assertRaises(RegistryError):
            await self.groups.split('parent',['request','missing'],self.reviewer,expected_version=1)
        self.assertEqual(self.work.history('parent')['children'],[])
        self.assertEqual(self.work.get('parent')['version'],1)
        await self.groups.split('parent',['request','child-b'],self.reviewer,expected_version=1)
        self.registry.close();self.registry=Registry(self.path);self.work=WorkItems(self.registry);self.groups=WorkGroups(self.work)
        again=await self.groups.split('parent',['request','child-b'],self.reviewer,expected_version=1)
        self.assertEqual(len(again['children']),2)
        self.assertEqual(sum(e['kind']=='split' for e in again['events']),1)
        with self.assertRaisesRegex(RegistryError,'SPLIT_CONFLICT'):
            await self.groups.split('parent',['child-b','request'],self.reviewer,expected_version=1)
        with self.assertRaisesRegex(RegistryError,'SPLIT_ASSIGNMENT_FROZEN'):
            self.work.bind('request','other',expected_version=2)
        await self.groups.create('parent-2','另一汇总','goal',self.reviewer)
        with self.assertRaisesRegex(RegistryError,'CHILD_ALREADY_ASSIGNED'):
            await self.groups.split('parent-2',['request','child-b'],self.reviewer,expected_version=1)
        with self.assertRaisesRegex(RegistryError,'CHILD_NOT_READY_FOR_SPLIT'):
            await self.groups.split('parent-2',['parent-2','parent'],self.reviewer,expected_version=1)

    async def test_parent_never_dispatches_and_pending_children_never_pass(self):
        await self.ready()
        await self.groups.split('parent',['request','child-b'],self.reviewer,expected_version=1)
        with self.assertRaisesRegex(RegistryError,'WORK_ITEM_NOT_DISPATCHABLE'):
            await self.work.dispatch('parent',self.client,expected_version=2)
        with self.assertRaisesRegex(RegistryError,'CHILD_WORK_NOT_CONFIRMED'):
            await self.groups.collect('parent',self.reviewer,expected_version=2)
        with self.assertRaisesRegex(RegistryError,'GROUP_NOT_READY_FOR_REVIEW'):
            await self.groups.confirm('parent',self.reviewer,'accept','yes',expected_version=2)
        self.assertEqual(self.work.get('parent')['state'],'coordinating')
        self.assertEqual(self.client.requests,[])

    async def test_parent_rechecks_access_and_only_first_concurrent_decision_wins(self):
        await self.ready()
        await self.groups.split('parent',['request','child-b'],self.reviewer,expected_version=1)
        # 国家统计局 2024 年 12 月社会消费品零售总额，单位亿元。https://www.stats.gov.cn/sj/zxfb/202501/t20250117_1958327.html
        results={}
        async def get(run):
            blob=results[run]
            return {'id':run,'state':'succeeded','artifacts':[
                {'id':'result','size':len(blob),'digest':hashlib.sha256(blob).hexdigest()}]}
        async def content(run,artifact):return results[run]
        self.reviewer.get=get;self.reviewer.artifact=content
        self.second.runs=self.client.runs
        for child,client,amount in [('request',self.client,'化妆品类 345'),('child-b',self.second,'日用品类 738')]:
            row=await self.work.dispatch(child,client,expected_version=2)
            results[row['run_id']]=amount.encode()
            observed=await self.work.observe(child,self.reviewer,expected_version=row['version'])
            await self.work.confirm(child,self.reviewer,'accept','核对通过',expected_version=observed['version'])
        async def collect():
            return await self.groups.collect('parent',self.reviewer,expected_version=2)
        async def overlapping(run,artifact):
            self.reviewer.artifact=content
            await collect()
            return results[run]
        self.reviewer.artifact=overlapping
        with self.assertRaisesRegex(RegistryError,'WORK_ITEM_VERSION_CONFLICT'):await collect()
        parent=self.work.get('parent')
        self.assertEqual([c['run_id'] for c in parent['evidence']['children']],list(results))
        version=parent['version']
        async def decide(decision):
            return await self.groups.confirm('parent',self.reviewer,decision,'复核',expected_version=version)
        async def revoked(run,artifact):raise PermissionError()
        self.reviewer.artifact=revoked
        with self.assertRaises(PermissionError):await decide('accept')
        self.assertEqual(self.work.get('parent')['state'],'awaiting_group_review')

        # The first request is still reading evidence when the second decision commits.
        async def delayed(run,artifact):
            self.reviewer.artifact=content
            await decide('reject')
            return results[run]
        self.reviewer.artifact=delayed
        with self.assertRaisesRegex(RegistryError,'WORK_ITEM_VERSION_CONFLICT'):await decide('accept')
        committed=self.work.get('parent')
        self.assertEqual(committed['state'],'group_needs_revision')
        self.assertEqual(await decide('reject'),committed)
        events=self.work.history('parent')['events']
        self.assertEqual(sum(e['kind']=='group_human_decision' for e in events),1)
