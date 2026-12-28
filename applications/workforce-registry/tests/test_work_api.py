"""Changed-scope ASGI contract tests, using only No.N+1 and SDK-shaped fixtures."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import httpx
import test_registry as fixtures
from dios_workforce.service import create_app
from dios_workforce.registry import Registry
from dios_workforce.organization import Organization
from dios_workforce.workitems import WorkItems

class Runtime(fixtures.Client):
    def __init__(self):
        super().__init__();self.state='running';self.bad=False;self.offline=False;self.reads=0;self.artifact_kind='result'
        self.blob='真实的中文成果'.encode()
    async def get(self,id):
        self.reads+=1
        if self.offline:raise TimeoutError()
        return dict(id=id,state=self.state,artifacts=[dict(id='result',kind=self.artifact_kind,size=len(self.blob),digest=hashlib.sha256(self.blob).hexdigest())])
    async def artifact(self,run,id):return b'bad' if self.bad else self.blob

class WorkApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name);self.runtime=Runtime()
        r=Registry(self.path/'state');o=Organization(r)
        self.dep=o.save_department(dict(name='研发',parent_id=None,leader_id=None,active=True,expected_version=0),'admin')['id']
        self.other=o.save_department(dict(name='销售',parent_id=None,leader_id=None,active=True,expected_version=0),'admin')['id']
        r.template('assistant',1,fixtures.sample());r.revise('employee','assistant',1,{},expected_version=0,identity=fixtures.IDENTITY)
        await r.publish('employee',self.runtime,expected_version=1)
        with r.db:r.db.execute('INSERT INTO non1_assignments VALUES (?,?,?,?)',('employee',self.dep,'','runtime'))
        r.close()
        ops=[]
        for name,role,deps in [('admin','admin',None),('reader','reader',None),('scoped','admin',[self.other])]:
            token=self.path/(name+'.token');token.write_text(name+'x'*40);token.chmod(0o600)
            op=dict(id=name,role=role,token_file=str(token))
            if deps is not None:op['department_ids']=deps
            ops.append(op)
        self.config=dict(state_dir=str(self.path/'state'),organization='企业',operators=ops,accounts={'runtime':{}},templates={})
        self.http=httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config,client_factory=lambda _:self.runtime)),base_url='http://test')
    async def asyncTearDown(self):await self.http.aclose();self.tmp.cleanup()
    async def req(self,method,path,body=None,who='admin',status=200):
        res=await self.http.request(method,'/api/v1'+path,json=body,headers={'Authorization':'Bearer '+(self.path/(who+'.token')).read_text()})
        self.assertEqual(res.status_code,status,res.text)
        return res.json()
    async def create(self,mode='result',key='create'):
        self.payload=dict(key=key,title='资料分析',goal='核对来源并给出结论',department_id=self.dep,work_type='review',sample='first-item',completion=mode)
        return (await self.req('POST','/work-items',self.payload))['work_item']
    async def action(self,row,action,**values):
        return (await self.req('POST','/work-items/'+row['id']+'/'+action,dict(expected_version=row['version'],**values)))['work_item']
    async def running(self,mode='result'):
        row=await self.create(mode);row=await self.action(row,'assign',employee='employee')
        return await self.action(row,'dispatch')

    async def test_create_dispatch_lost_receipt_restart_and_result_completion(self):
        row=await self.create();again=await self.req('POST','/work-items',self.payload);self.assertEqual(again['work_item']['id'],row['id'])
        await self.req('POST','/work-items',dict(self.payload,title='不同'),status=409)
        row=await self.action(row,'assign',employee='employee');version=row['version'];self.runtime.fail=True
        await self.req('POST',f"/work-items/{row['id']}/dispatch",dict(expected_version=version),status=503)
        await self.http.aclose();self.http=httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config,client_factory=lambda _:self.runtime)),base_url='http://test')
        row=await self.action(row,'dispatch');self.assertEqual(len(self.runtime.runs),1)
        replay=await self.req('POST',f"/work-items/{row['id']}/dispatch",dict(expected_version=version));self.assertEqual(replay['work_item']['run_id'],row['run_id'])
        self.runtime.state='succeeded';row=await self.action(row,'refresh')
        self.assertEqual((row['status'],row['decision']['mode']),('completed','result'))
        detail=await self.req('GET',f"/work-items/{row['id']}");self.assertIn('completion_condition_met',[x['kind'] for x in detail['events']])
        self.assertNotIn('human_decision',[x['kind'] for x in detail['events']])

    async def test_answer_returns_verified_summary_only(self):
        row=await self.running()
        path=f"/work-items/{row['id']}/rounds/1/answer"
        # IANA tzdb zone.tab (public domain)
        summary='JP\t+353916+1394441\tAsia/Tokyo'
        self.runtime.blob=json.dumps(dict(summary=summary,evidence=['internal'])).encode()
        self.runtime.state='succeeded'
        await self.action(row,'refresh')
        self.assertEqual(await self.req('GET',path,who='reader'),{'summary':summary})
        await self.req('GET',path,who='scoped',status=403)
        self.runtime.bad=True
        self.assertEqual((await self.req('GET',path,status=409))['error'],'ARTIFACT_INTEGRITY_FAILED')
        self.runtime.artifact_kind='stdout'
        self.assertEqual((await self.req('GET',path,status=409))['error'],'RESULT_EVIDENCE_REQUIRED')

    async def test_answer_uses_rotated_execution_token_without_restart_or_redispatch(self):
        row=await self.running()
        summary='JP\t+353916+1394441\tAsia/Tokyo'  # IANA tzdb zone.tab
        self.runtime.blob=json.dumps({'summary':summary}).encode()
        self.runtime.state='succeeded'
        await self.action(row,'refresh')
        path=f"/work-items/{row['id']}/rounds/1/answer"
        token=self.path/'runtime.token'
        self.config['accounts']['runtime']=dict(base_url='http://127.0.0.1',token_file=str(token))
        await self.http.aclose()
        self.http=httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config)),base_url='http://test')
        with patch('dios_workforce.cli.TaskClient') as sdk:
            sdk.return_value.get.return_value=await self.runtime.get(row['run_id'])
            sdk.return_value.artifact.return_value=self.runtime.blob
            for secret in ('a'*43,'b'*43):
                staged=token.with_suffix('.next')
                staged.write_text(secret);staged.chmod(0o600);staged.replace(token)
                self.assertEqual(await self.req('GET',path,who='reader'),{'summary':summary})
                self.assertEqual(sdk.call_args.args[1],secret)
            token.unlink()
            await self.req('GET',path,who='reader',status=503)
            self.assertEqual(sdk.call_count,2)
            sdk.return_value.submit.assert_not_called()

    async def test_answer_rechecks_employee_binding_after_download(self):
        row=await self.running()
        self.runtime.blob=b'{"summary":"Asia/Tokyo"}'
        self.runtime.state='succeeded'
        await self.action(row,'refresh')
        async def reassign(run,id):
            r=Registry(self.path/'state')
            with r.db:r.db.execute("UPDATE non1_assignments SET account='other' WHERE employee='employee'")
            r.close()
            return self.runtime.blob
        self.runtime.artifact=reassign
        result=await self.req('GET',f"/work-items/{row['id']}/rounds/1/answer",status=409)
        self.assertEqual(result,{'error':'WORK_ITEM_VERSION_CONFLICT'})

    async def test_answer_without_summary_never_exposes_raw_output(self):
        row=await self.running()
        self.runtime.blob=b'{"evidence":["internal"]}'
        self.runtime.state='succeeded'
        await self.action(row,'refresh')
        self.assertEqual(await self.req('GET',f"/work-items/{row['id']}/rounds/1/answer"),{'summary':None})

    async def test_manual_rework_retains_two_rounds_and_old_artifacts(self):
        row=await self.running('manual');self.runtime.state='succeeded';row=await self.action(row,'refresh')
        self.assertEqual(row['status'],'awaiting_review');row=await self.action(row,'confirm',decision='reject',note='补充出处')
        oldrun=row['run_id'];row=await self.action(row,'rework',key='round-two',goal='补充出处')
        row=await self.action(row,'dispatch');self.assertNotEqual(row['run_id'],oldrun)
        row=await self.action(row,'refresh');row=await self.action(row,'confirm',decision='accept',note='已核实')
        detail=await self.req('GET',f"/work-items/{row['id']}");self.assertEqual(len(detail['rounds']),2)
        self.assertEqual(detail['rounds'][0]['run_id'],oldrun);self.assertEqual(detail['rounds'][0]['decision']['actor'],'admin')
        response=await self.http.get('/api/v1/work-items/'+row['id']+'/rounds/1/artifacts/result',headers={'Authorization':'Bearer '+(self.path/'admin.token').read_text()})
        self.assertEqual(response.content,self.runtime.blob)
        self.assertEqual(len(self.runtime.runs),2)

    async def test_scope_filters_read_only_and_legacy_mapping_no_network(self):
        row=await self.running();reads=self.runtime.reads
        await self.req('POST','/work-items',self.payload,who='reader',status=403)
        await self.req('GET',f"/work-items/{row['id']}",who='scoped',status=403)
        self.assertEqual((await self.req('GET','/work-items',who='scoped'))['total'],0)
        self.assertEqual((await self.req('GET','/work-items?status=in_progress&q=资料',who='reader'))['total'],1)
        self.assertEqual((await self.req('GET','/work-items?status=completed'))['total'],0)
        self.assertEqual(self.runtime.reads,reads)
        r=Registry(self.path/'state');w=WorkItems(r)
        reviewer=fixtures.Client();reviewer.owner=dict(fixtures.IDENTITY,subject='human',id='human')
        await w.create('legacy','旧工作','review','first-item','旧目标',reviewer);w.bind('legacy','employee',expected_version=1)
        before=w.get('legacy');r.close()
        old=(await self.req('GET','/work-items/legacy'))['work_item'];self.assertTrue(old['read_only']);self.assertEqual(old['raw_state'],'bound');self.assertEqual(old['status'],'assigned')
        await self.req('POST','/work-items/legacy/dispatch',dict(expected_version=2),status=409)
        r=Registry(self.path/'state');self.assertEqual(WorkItems(r).get('legacy'),before);r.close()

    async def test_observation_failure_integrity_and_optimistic_version(self):
        row=await self.running('manual');self.runtime.offline=True
        await self.req('POST',f"/work-items/{row['id']}/refresh",dict(expected_version=row['version']),status=503)
        current=(await self.req('GET',f"/work-items/{row['id']}"))['work_item']
        self.assertEqual(current['state'],row['state']);self.assertEqual(current['version'],row['version'])
        self.assertEqual(current['metadata']['observation_error'],'UPSTREAM_UNCONFIRMED');self.assertEqual(len(self.runtime.runs),1)
        self.runtime.offline=False;self.runtime.state='succeeded';self.runtime.bad=True
        await self.req('POST',f"/work-items/{row['id']}/refresh",dict(expected_version=row['version']),status=409)
        current=(await self.req('GET',f"/work-items/{row['id']}"))['work_item'];self.assertIsNone(current['evidence']);self.assertIsNone(current['decision'])
        self.runtime.bad=False;row=await self.action(row,'refresh');self.assertIsNone(row['metadata']['observation_error'])
        await self.req('POST',f"/work-items/{row['id']}/confirm",dict(expected_version=1,decision='accept',note='旧版本'),status=409)
        self.runtime.bad=True
        await self.req('POST',f"/work-items/{row['id']}/confirm",dict(expected_version=row['version'],decision='accept',note='不应通过'),status=409)

    async def test_no_required_human_and_legacy_cli_cannot_bypass_app_policy(self):
        row=await self.running('manual');r=Registry(self.path/'state');w=WorkItems(r)
        with self.assertRaisesRegex(Exception,'APPLICATION_REVIEW_POLICY_REQUIRED'):await w.observe(row['id'],self.runtime,expected_version=row['version'])
        r.close()
        self.assertIsNone(row['reviewer'])
        await self.req('POST','/work-items',dict(self.payload,key='date',due_at='2026-12-06T12:00:00'),status=422)

    async def test_failed_retry_requires_terminal_evidence_and_keeps_attempt(self):
        row=await self.running();self.runtime.state='failed';row=await self.action(row,'refresh')
        self.assertEqual(row['status'],'execution_failed');oldrun=row['run_id']
        self.runtime.state='running'
        await self.req('POST',f"/work-items/{row['id']}/retry",dict(expected_version=row['version'],key='retry',goal='重试'),status=409)
        self.runtime.state='failed';version=row['version'];row=await self.action(row,'retry',key='retry',goal='重试')
        await self.req('POST',f"/work-items/{row['id']}/retry",dict(expected_version=version,key='retry',goal='重试'))
        row=await self.action(row,'dispatch');detail=await self.req('GET',f"/work-items/{row['id']}")
        self.assertEqual(len(detail['rounds']),2);self.assertEqual(detail['rounds'][0]['run_id'],oldrun)
        self.assertEqual(detail['rounds'][0]['state'],'execution_failed');self.assertEqual(len(self.runtime.runs),2)

    async def test_logs_alone_do_not_complete_work(self):
        row=await self.running();self.runtime.state='succeeded';self.runtime.artifact_kind='log'
        await self.req('POST',f"/work-items/{row['id']}/refresh",dict(expected_version=row['version']),status=409)
        current=(await self.req('GET',f"/work-items/{row['id']}"))['work_item']
        self.assertEqual(current['state'],'running');self.assertIsNone(current['decision'])

    async def test_relationship_history_respects_department_scope(self):
        parent=await self.create(key='parent')
        child=(await self.req('POST','/work-items',dict(self.payload,key='child',department_id=self.other)))['work_item']
        comp=(await self.req('POST','/work-items',dict(self.payload,key='comp')))['work_item']
        r=Registry(self.path/'state')
        with r.db:
            r.db.execute('INSERT INTO work_children VALUES (?,?,?)',(parent['id'],child['id'],0))
            r.db.execute('INSERT INTO work_compensations VALUES (?,?,?,?,?,NULL)',(parent['id'],1,comp['id'],'{}','{}'))
        r.close()
        detail=await self.req('GET',f"/work-items/{parent['id']}")
        self.assertEqual({x['relation'] for x in detail['relations']},{'child','compensation'})
        scoped=await self.req('GET',f"/work-items/{child['id']}",who='scoped')
        self.assertEqual(scoped['relations'],[])

    async def retail_group(self):
        second=Runtime()
        second.owner=dict(second.owner,id='agent-b',subject='subject:b',actor='actor:b')
        second.runs=self.runtime.runs
        r=Registry(self.path/'state')
        r.revise('analyst','assistant',1,{'role':'核算'},expected_version=0,identity=second.owner)
        await r.publish('analyst',second,expected_version=1)
        with r.db:r.db.execute('INSERT INTO non1_assignments VALUES (?,?,?,?)',('analyst',self.dep,'','second'))
        r.close()
        await self.http.aclose()
        self.config['accounts']['second']={'name':'second'}
        app=create_app(self.config,client_factory=lambda a:second if a.get('name')=='second' else self.runtime)
        self.http=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test')
        rows=[await self.action(await self.create(key=k),'assign',employee=k) for k in ('employee','analyst')]
        data=dict(key='retail',title='销售复核',goal='核对两类销售额',department_id=self.dep,children=[r['id'] for r in rows])
        return rows,second,data

    async def test_group_collects_only_recovered_rounds_after_takeover_and_retry(self):
        from test_intervention_api import Runtime as InterventionRuntime
        self.runtime=InterventionRuntime()
        rows,second,data=await self.retail_group()
        parent=(await self.req('POST','/work-groups',data))['work_item']
        first,other=[await self.action(row,'dispatch') for row in rows]
        url='/work-items/'+first['id']
        self.runtime.offline=True
        await self.req('POST',url+'/refresh',dict(expected_version=first['version']),status=503)
        self.runtime.offline=False
        take=dict(key='check',reason='复核原表列序')
        await self.req('POST',url+'/takeover',dict(take,expected_version=first['version']),who='scoped',status=403)
        pending=await self.action(first,'takeover',**take)
        self.runtime.state='cancelled'
        owned=await self.action(pending,'takeover/reconcile')
        second.state='failed'
        failed=await self.action(other,'refresh')
        await self.req('POST','/work-items/'+parent['id']+'/collect',dict(expected_version=parent['version']),status=409)
        resumed=await self.action(owned,'handback',key='resume',goal='核对化妆品类',note='按12月列复核')
        retried=await self.action(failed,'retry',key='retry',goal='核对日用品类')
        current=[]
        for row,c,text in zip([resumed,retried],[self.runtime,second],['化妆品类 345','日用品类 738']):
            row=await self.action(row,'dispatch')
            c.blob=text.encode();c.state='succeeded'
            current.append(await self.action(row,'refresh'))
        self.assertEqual(len({x['run_id'] for x in [first,other,*current]}),4)
        group=await self.action(parent,'collect')
        self.assertEqual(group['state'],'awaiting_group_review')
        self.assertIsNone(group['decision'])
        self.assertEqual([(x['round_number'],x['run_id']) for x in group['evidence']['children']],
                         [(2,x['run_id']) for x in current])
        ops=await self.req('GET','/work-operations?q=销售复核')
        self.assertEqual(ops['summary']['takeover']['taken_over'],1)
        self.assertEqual(ops['summary']['pending_groups'],1)
        self.assertEqual({x['id']:[r['run_id'] for r in x['runs']] for x in ops['items']},
                         {old['id']:[old['run_id'],new['run_id']] for old,new in zip([first,other],current)})

    async def test_group_collects_separate_runs_and_rechecks_before_manual_review(self):
        token=self.path/'lead.token';token.write_text('lead'+'x'*40);token.chmod(0o600)
        self.config['operators'].append(dict(id='lead',role='admin',department_ids=[self.dep],token_file=str(token)))
        rows,second,data=await self.retail_group()
        await self.req('POST','/work-groups',data,who='scoped',status=403)
        await self.req('POST','/work-groups',dict(data,department_id=self.other),status=409)
        parent=(await self.req('POST','/work-groups',data))['work_item']
        self.assertEqual((await self.req('POST','/work-groups',data))['work_item'],parent)
        path='/work-items/'+parent['id']
        await self.req('POST',path+'/collect',dict(expected_version=parent['version']),status=409)
        # 国家统计局 2024 年 12 月限额以上单位零售额（亿元）
        for row,c,text in zip(rows,[self.runtime,second],['化妆品类 345','日用品类 738']):
            c.blob=text.encode();c.state='succeeded'
            await self.action(await self.action(row,'dispatch'),'refresh')
        group=(await self.req('POST',path+'/collect',dict(expected_version=parent['version']),who='lead'))['work_item']
        self.assertEqual(group['status'],'awaiting_review')
        self.assertIsNone(group['decision'])
        self.assertEqual([x['id'] for x in group['evidence']['children']],data['children'])
        self.assertEqual(len(set(x['run_id'] for x in group['evidence']['children'])),2)
        query='/work-operations?q=销售复核&attention=true&limit=1'
        ops=await self.req('GET',query)
        self.assertEqual((ops['total'],len(ops['items']),ops['summary']['pending_groups']),(2,1,1))
        self.assertEqual(ops['items'][0]['group'],dict(id=parent['id'],title=data['title'],state=group['state']))
        self.assertEqual((await self.req('GET','/work-operations'))['summary']['untraced_work'],0)
        self.assertEqual((await self.req('GET',query,who='scoped'))['total'],0)
        vote=dict(expected_version=group['version'],decision='accept',note='核对通过')
        await self.req('POST',path+'/confirm',vote,who='reader',status=403)
        second.bad=True
        await self.req('POST',path+'/confirm',vote,status=409)
        second.bad=False
        result=await self.req('POST',path+'/confirm',vote)
        self.assertEqual(result['work_item']['decision']['actor'],'admin')
        self.assertEqual([(e['kind'],e['details'].get('actor')) for e in result['events']],
                         [('split','admin'),('group_collected','lead'),('group_human_decision','admin')])
        self.assertEqual((await self.req('POST',path+'/confirm',vote))['events'],result['events'])
        self.assertEqual((await self.req('GET',query))['total'],0)
        self.assertEqual((await self.req('GET','/work-operations'))['summary']['pending_groups'],0)
        self.assertEqual(result['work_item']['status'],'completed')
