"""Operations view: existing scope, and metrics from recorded work facts only."""
import csv
import io
import json
import unittest
from dios_workforce.registry import Registry
from dios_workforce.work_operations import cell, deadline_status
from dios_workforce.workitems import reported_cost, run_timing, settlement_rows
import test_intervention_api as hil
import test_work_api as work


class WorkOperationsTests(unittest.IsolatedAsyncioTestCase):
    req=work.WorkApiTests.req
    create=work.WorkApiTests.create
    action=work.WorkApiTests.action
    asyncTearDown=work.WorkApiTests.asyncTearDown

    async def asyncSetUp(self):
        await work.WorkApiTests.asyncSetUp(self)
        self.runtime=hil.Runtime()

    async def start(self,key,mode='result'):
        row=await self.create(mode,key);row=await self.action(row,'assign',employee='employee')
        return await self.action(row,'dispatch')

    async def finish(self,key):
        row=await self.start(key);self.runtime.state='succeeded'
        row=await self.action(row,'refresh');self.runtime.state='running'
        self.assertEqual(row['status'],'completed')
        return row

    def sql(self,statement,values):
        r=Registry(self.path/'state')
        try:
            with r.db:r.db.execute(statement,values)
        finally:r.close()

    def times(self,id,start,end):
        self.sql("UPDATE work_events SET created=? WHERE work_id=? AND kind='dispatched'",(start,id))
        self.sql("UPDATE work_events SET created=? WHERE work_id=? AND kind='completion_condition_met'",(end,id))

    async def test_scope_filters_and_no_runtime_access(self):
        row=await self.start('one');reads=self.runtime.reads
        self.assertEqual((await self.http.get('/api/v1/work-operations')).status_code,401)
        for who in ('admin','reader'):
            result=await self.req('GET','/work-operations',who=who)
            self.assertEqual([x['id'] for x in result['items']],[row['id']])
            self.assertEqual(result['items'][0]['runs'],[dict(round_number=1,run_id=row['run_id'],reported_cost=None,employee_revision=1,job_id=None)])
        for path in ('/work-operations','/work-operations?department_id='+self.dep):
            hidden=await self.req('GET',path,who='scoped')
            self.assertEqual((hidden['total'],hidden['items']),(0,[]))
            self.assertEqual((hidden['summary']['traced_work'],hidden['summary']['untraced_work']),(0,0))
        for query,total in [('status=in_progress&q=资料',1),('status=completed',0),('employee=employee',1),
                            ('employee=missing',0),('department_id='+self.dep,1),('department_id='+self.other,0)]:
            self.assertEqual((await self.req('GET','/work-operations?'+query))['total'],total,query)
        self.assertEqual(self.runtime.reads,reads)

    async def test_job_filter_uses_each_run_revision_before_paging_and_export(self):
        async def change_job(name):
            job=await self.req('POST','/jobs',dict(name=name,responsibilities='复核资料'))
            r=Registry(self.path/'state')
            try:
                draft=r.revise('employee','assistant',1,dict(job_id=job['id']),expected_version=r.get('employee')['version'])
                await r.publish('employee',self.runtime,expected_version=draft['version'])
            finally:r.close()
            return job['id']

        await self.create(key='draft');await self.start('unassigned')
        old=await change_job('资料审查')
        row=await self.start('review','manual');self.runtime.state='succeeded'
        row=await self.action(row,'refresh');row=await self.action(row,'confirm',decision='reject',note='补充出处')
        new=await change_job('资料复核')
        row=await self.action(row,'rework',key='again',goal='补充出处');row=await self.action(row,'dispatch')
        await self.req('PUT','/jobs/'+old,dict(name='资料审查',responsibilities='复核资料',active=False,expected_version=1))
        other=await self.start('other');reads=self.runtime.reads
        query='?job_id='+old
        prior=await self.req('GET','/work-operations'+query,who='reader')
        self.assertEqual([x['id'] for x in prior['items']],[row['id']])
        self.assertEqual((prior['summary']['traced_work'],prior['summary']['untraced_work']),(1,0))
        runs=prior['items'][0]['runs']
        self.assertEqual([(x['job_id'],x['employee_revision']) for x in runs],[(old,2),(new,3)])
        self.assertEqual(json.loads((await self.export(query,who='reader'))[0]['runs']),runs)
        self.assertEqual((await self.req('GET','/work-operations'+query,who='scoped'))['total'],0)
        self.assertEqual(await self.export(query,who='scoped'),[])
        query='?job_id='+new+'&employee=employee'
        page=await self.req('GET','/work-operations'+query+'&limit=1&offset=1')
        self.assertEqual((page['total'],page['summary']['traced_work'],page['items']),(2,2,prior['items']))
        self.assertEqual([x['id'] for x in await self.export(query)],[other['id'],row['id']])
        self.assertEqual(self.runtime.reads,reads)

    async def test_missing_employee_revision_keeps_run_with_unknown_job(self):
        row=await self.start('legacy')
        self.sql('UPDATE work_items SET employee_revision=NULL WHERE id=?',(row['id'],))
        result=await self.req('GET','/work-operations')
        self.assertEqual(result['items'][0]['runs'],[dict(round_number=1,run_id=row['run_id'],reported_cost=None,
            employee_revision=None,job_id=None)])
        self.assertEqual(await self.export('?job_id=missing'),[])

    async def test_empty_and_untraced_work_have_no_rates(self):
        await self.create(key='draft')
        result=await self.req('GET','/work-operations');summary=result['summary']
        self.assertEqual((summary['traced_work'],summary['untraced_work'],result['items']),(0,1,[]))
        self.assertIsNone(summary['completion']['rate']);self.assertIsNone(summary['takeover']['rate'])
        self.assertIsNone(summary['elapsed']['average_seconds'])

    async def test_completion_elapsed_and_unknown_cost(self):
        first=await self.finish('first');second=await self.finish('second')
        await self.start('open');await self.create(key='draft')
        self.times(first['id'],100,160)
        self.sql("DELETE FROM work_events WHERE work_id=? AND kind='dispatched'",(second['id'],))
        result=await self.req('GET','/work-operations?limit=1');summary=result['summary']
        self.assertEqual((len(result['items']),result['total'],summary['untraced_work']),(1,3,1))
        self.assertEqual(summary['completion']['completed'],2);self.assertAlmostEqual(summary['completion']['rate'],2/3)
        self.assertEqual(summary['elapsed'],dict(measured=1,unknown=1,average_seconds=60))
        self.assertEqual(summary['cost'],dict(status='unknown',value=None))
        items={x['id']:x for x in (await self.req('GET','/work-operations'))['items']}
        self.assertEqual(items[first['id']]['elapsed_seconds'],60)
        self.assertIsNone(items[second['id']]['elapsed_seconds'])
        self.assertTrue(all(x['cost'] is None for x in items.values()))

    async def test_takeover_counts_once_confirmed_and_survives_handback(self):
        await self.start('normal');row=await self.start('taken')
        row=await self.action(row,'takeover',key='take',reason='需要人工')
        self.assertEqual(row['status'],'takeover_pending')
        takeover=(await self.req('GET','/work-operations'))['summary']['takeover']
        self.assertEqual(takeover,dict(taken_over=0,pending=1,rate=0))
        self.runtime.state='cancelled';row=await self.action(row,'takeover/reconcile')
        row=await self.action(row,'handback',key='back',goal='继续',note='已补充')
        self.assertIsNone(row['run_id'])
        result=await self.req('GET','/work-operations')
        self.assertEqual(result['summary']['takeover'],dict(taken_over=1,pending=0,rate=0.5))
        item=next(x for x in result['items'] if x['id']==row['id'])
        self.assertEqual([x['round_number'] for x in item['runs']],[1])

    async def test_takeover_before_any_run_is_not_counted(self):
        row=await self.create(key='early');row=await self.action(row,'assign',employee='employee')
        row=await self.action(row,'takeover',key='take',reason='派发前接管')
        row=await self.action(row,'handback',key='back',goal='继续',note='可以执行')
        await self.action(row,'dispatch')
        summary=(await self.req('GET','/work-operations'))['summary']
        self.assertEqual(summary['traced_work'],1)
        self.assertEqual(summary['takeover'],dict(taken_over=0,pending=0,rate=0))

    async def test_revision_requests_count_recorded_human_rejections(self):
        auto=await self.finish('auto');row=await self.start('manual','manual');self.runtime.state='succeeded'
        for key in ('second','third'):
            row=await self.action(row,'refresh');row=await self.action(row,'confirm',decision='reject',note='补充出处')
            row=await self.action(row,'rework',key=key,goal='补充出处');row=await self.action(row,'dispatch')
        row=await self.action(row,'refresh');row=await self.action(row,'confirm',decision='accept',note='已核实')
        result=await self.req('GET','/work-operations')
        self.assertEqual(result['summary']['rework'],dict(works=1))
        self.assertEqual({x['id']:x['revision_requests'] for x in result['items']},{auto['id']:0,row['id']:2})
        self.assertEqual({x['id']:x['revision_requests'] for x in await self.export()},{auto['id']:'0',row['id']:'2'})
        hidden=await self.req('GET','/work-operations',who='scoped')
        self.assertEqual(hidden['summary']['rework'],dict(works=0))

    async def export(self,query='',who='admin'):
        res=await self.http.get('/api/v1/work-operations/export'+query,
            headers={'Authorization':'Bearer '+(self.path/(who+'.token')).read_text()})
        self.assertEqual(res.status_code,200,res.text)
        self.assertEqual(res.headers['content-type'],'text/csv; charset=utf-8')
        self.assertEqual(res.headers['cache-control'],'no-store')
        return list(csv.DictReader(io.StringIO(res.content.decode('utf-8-sig'),newline='')))

    async def test_export_scope_and_filters_match_operations(self):
        own=await self.start('own');moved=await self.start('moved');await self.create(key='draft')
        self.sql('UPDATE non1_work_metadata SET department_id=? WHERE work_id=?',(self.other,moved['id']))
        reads=self.runtime.reads
        self.assertEqual((await self.http.get('/api/v1/work-operations/export')).status_code,401)
        self.assertEqual({x['id'] for x in await self.export()},{own['id'],moved['id']})
        self.assertEqual([x['id'] for x in await self.export(who='scoped')],[moved['id']])
        self.assertEqual(await self.export('?department_id='+self.dep,who='scoped'),[])
        for query in ('?q=资料&status=in_progress','?q='+own['id'],'?status=completed','?employee=employee',
                      '?employee=missing','?department_id='+self.dep,'?department_id='+self.other):
            expected=(await self.req('GET','/work-operations'+query))['items']
            self.assertEqual([x['id'] for x in await self.export(query)],[x['id'] for x in expected],query)
        self.assertEqual(self.runtime.reads,reads)

    async def test_deadline_attention_and_export(self):
        from datetime import datetime,timezone,timedelta
        due=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()
        open_row=await self.start('pending-deadline')
        done=await self.finish('missed-deadline')
        for row in (open_row,done):
            self.sql('UPDATE non1_work_metadata SET due_at=? WHERE work_id=?',(due,row['id']))
        ops=await self.req('GET','/work-operations?attention=true')
        self.assertEqual((ops['total'],ops['summary']['overdue']),(1,1))
        self.assertEqual(ops['items'][0]['id'],open_row['id'])
        self.assertEqual({x['id']:x['deadline_status'] for x in await self.export()},
                         {open_row['id']:'overdue',done['id']:'late'})
        self.assertEqual(deadline_status('1970-01-01T08:00:00+08:00',True,0,1),'on_time')
        self.assertEqual(deadline_status(due,True,None,0),'unknown')
        self.assertEqual(deadline_status('2025-01-17',False,None,0),'unknown')

    async def test_attention_filters_before_summary_pages_and_export(self):
        expected=set()
        for state in ('execution_failed','takeover_pending','human_owned','dispatching','future_state'):
            row=await self.start(state);expected.add(row['id'])
            self.sql('UPDATE work_items SET state=? WHERE id=?',(state,row['id']))
        flagged=await self.start('flagged');expected.add(flagged['id'])
        self.sql("INSERT INTO work_takeovers VALUES (?,?,'{}','pending',NULL)",(flagged['id'],1))
        for state in ('running','awaiting_confirmation','needs_revision','confirmed'):
            row=await self.start(state);self.sql('UPDATE work_items SET state=? WHERE id=?',(state,row['id']))
        draft=await self.create(key='draft')
        self.sql("UPDATE work_items SET state='dispatching' WHERE id=?",(draft['id'],))
        reads=self.runtime.reads
        result=await self.req('GET','/work-operations?attention=true');summary=result['summary']
        self.assertEqual({x['id'] for x in result['items']},expected)
        self.assertEqual((result['total'],summary['traced_work'],summary['untraced_work']),(6,6,0))
        self.assertEqual((summary['completion']['completed'],summary['takeover']['pending']),(0,1))
        page=await self.req('GET','/work-operations?attention=true&limit=2&offset=2')
        self.assertEqual((page['items'],page['total'],page['summary']),(result['items'][2:4],6,summary))
        self.assertEqual([x['id'] for x in await self.export('?attention=true')],[x['id'] for x in result['items']])
        default=await self.req('GET','/work-operations')
        self.assertEqual((default['total'],default['summary']['untraced_work']),(10,1))
        self.assertEqual(await self.req('GET','/work-operations?attention=false'),default)
        self.assertEqual(len(await self.export()),10)
        self.assertEqual((await self.req('GET','/work-operations?attention=true&status=completed'))['total'],0)
        self.assertEqual((await self.req('GET','/work-operations?attention=true',who='scoped'))['total'],0)
        self.sql('UPDATE non1_work_metadata SET department_id=? WHERE work_id=?',(self.other,flagged['id']))
        scoped=await self.req('GET','/work-operations?attention=true',who='scoped')
        self.assertEqual([x['id'] for x in scoped['items']],[flagged['id']])
        self.assertEqual([x['id'] for x in await self.export('?attention=true',who='scoped')],[flagged['id']])
        self.assertEqual(self.runtime.reads,reads)

    async def test_export_keeps_unknown_values_and_run_trace(self):
        first=await self.finish('first');second=await self.finish('second')
        self.times(first['id'],100,160)
        self.sql("DELETE FROM work_events WHERE work_id=? AND kind='dispatched'",(second['id'],))
        rows={x['id']:x for x in await self.export()}
        self.assertEqual(float(rows[first['id']]['elapsed_seconds']),60)
        self.assertEqual(rows[second['id']]['elapsed_seconds'],'unknown')
        for row in (first,second):
            self.assertEqual((rows[row['id']]['completed'],rows[row['id']]['cost']),('true','unknown'))
            self.assertEqual(json.loads(rows[row['id']]['runs']),[dict(round_number=1,run_id=row['run_id'],reported_cost=None,employee_revision=1,job_id=None)])

    async def test_observed_queue_and_closed_wait_follow_run_into_export(self):
        row=await self.start('timing');original=self.runtime.get
        claim=dict(phase='claimed',epoch=1,started_at=102)
        wait=dict(phase='waiting_model',epoch=1,duration_seconds=0,clock_anomaly=False)
        diag=dict(time_basis='control_plane_received',attempts_has_more=False,stages=[claim,wait])
        async def get(id):return dict(await original(id),created_at=100,diagnostics=diag)
        self.runtime.get=get
        refreshed=await self.action(row,'refresh')
        self.assertEqual(row['version'],refreshed['version'])
        reads=self.runtime.reads
        runs=(await self.req('GET','/work-operations'))['items'][0]['runs']
        self.assertEqual(runs[0]['timing'],dict(queue_seconds=2,model_wait_seconds=0))
        self.assertEqual(json.loads((await self.export())[0]['runs']),runs)
        self.assertEqual(self.runtime.reads,reads)
        run=dict(created_at=100,diagnostics=diag)
        diag['stages'].append(dict(wait,epoch=2,duration_seconds=3))
        self.assertEqual(run_timing(run)['model_wait_seconds'],3)
        wait['clock_anomaly']=True
        self.assertIsNone(run_timing(run)['model_wait_seconds'])
        wait.update(clock_anomaly=False,duration_seconds=None)
        self.assertIsNone(run_timing(dict(run,created_at=105)))
        diag['attempts_has_more']=True
        await self.action(refreshed,'refresh')
        self.assertNotIn('timing',(await self.req('GET','/work-operations'))['items'][0]['runs'][0])

    async def test_late_settlements_preserve_accepted_result_and_hide_proof(self):
        row=await self.finish('ledger')
        url='/work-items/'+row['id'];original=self.runtime.get
        before=await self.req('GET',url)
        line=dict(attempt_id='attempt-1',state='settled',account_id='private-account',
                  actual=0,unit='micro:USD',settlement_basis='provider_statement',evidence={'digest':'private-proof'})
        budget=dict(at_limit=False,items=[line,dict(line,actual=1000001,settlement_basis='operator_reconciliation'),
            dict(line,unit='tokens'),dict(line,state='reserved_unreconciled',reserved=300,actual=None)])
        async def get(id):return dict(await original(id),state='succeeded',consumption_budget=budget)
        self.runtime.get=get
        for who in ('reader','scoped'):
            await self.req('POST',url+'/refresh',dict(expected_version=row['version']),who=who,status=403)
        await self.req('POST',url+'/refresh',dict(expected_version=row['version']-1),status=409)
        for _ in range(2):
            refreshed=await self.action(row,'refresh')
            for key in ('version','state','decision','evidence'):self.assertEqual(refreshed[key],row[key])
        after=await self.req('GET',url)
        self.assertEqual(len(after['events']),len(before['events'])+1)
        self.assertNotIn('private-',str(after))
        ops=await self.req('GET','/work-operations')
        self.assertEqual(ops['summary']['reconciled_runs'],1)
        self.assertIsNone(ops['summary']['cost']['value'])
        runs=ops['items'][0]['runs']
        self.assertEqual([(v['amount'],v['basis']) for v in runs[0]['settlements']],
                         [('0','provider_statement'),('1.000001','operator_reconciliation'),(None,None)])
        self.assertEqual(json.loads((await self.export())[0]['runs']),runs)
        self.assertEqual((await self.req('GET','/work-operations',who='scoped'))['summary']['reconciled_runs'],0)
        budget['at_limit']=True
        self.assertIsNone(settlement_rows(dict(consumption_budget=budget)))
        for bad in (True,-1,1.1,'0',None):
            self.assertIsNone(settlement_rows(dict(consumption_budget=dict(at_limit=False,items=[dict(line,actual=bad)]))))

    async def test_reported_cost_keeps_latest_snapshot_without_totals(self):
        def usage(*items):return dict(evidence_level='agent_reported',settlement='unreconciled',items=list(items))
        def item(sequence,amount,**extra):
            return dict(dict(kind='acp_session',quality='reported',aggregation='session_snapshot',attempt_id='attempt-1',
                sequence=sequence,recorded_at=100+sequence,values=dict(cost=dict(amount=amount,unit='USD',note='drop'))),**extra)
        row=await self.start('cost');original=self.runtime.get
        async def get(id):return dict(await original(id),model_usage=self.usage)
        self.runtime.get=get
        self.usage=usage(item(2,'0.25'),item(1,'0.10'));version=row['version']
        row=await self.action(row,'refresh');self.assertEqual(row['version'],version)
        expected=dict(amount='0.25',unit='USD',attempt_id='attempt-1',sequence=2,recorded_at=102)
        reads=self.runtime.reads;result=await self.req('GET','/work-operations')
        self.assertEqual(result['summary']['cost_coverage'],dict(reported=1,runs=1))
        self.assertEqual(result['items'][0]['runs'][0]['reported_cost'],expected)
        self.assertEqual(json.loads((await self.export())[0]['runs'])[0]['reported_cost'],expected)
        self.assertEqual((result['items'][0]['cost'],result['summary']['cost']),(None,dict(status='unknown',value=None)))
        self.assertEqual(self.runtime.reads,reads)
        for bad in (None,[],dict(items={}),usage(None),dict(usage(item(3,'1')),settlement='settled'),usage(item(3,1.5)),
                    usage(item(3,'bad')),usage(item(3,'NaN')),usage(item(3,'9'*99)),usage(item(3,'1',attempt_id=[])),usage(item(True,'1')),
                    usage(item(3,'1',recorded_at='bad')),usage(item(3,'1',values=dict(cost=dict(amount='1',unit='usd!')))),
                    usage(item(2,'0.25'),item(3,'-1'))):
            self.assertIsNone(reported_cost(dict(model_usage=bad)),bad)
        invalid=item(1,None,quality='invalid',values={},attempt_id='attempt-2',recorded_at=110)
        previous=item(2,'0.25')
        self.assertIsNone(reported_cost(dict(model_usage=usage(previous,invalid))))
        self.assertEqual(reported_cost(dict(model_usage=usage(invalid,item(4,'0',recorded_at=111))))['amount'],'0')
        self.usage=usage(invalid,previous);self.runtime.state='succeeded'
        row=await self.action(row,'refresh');self.assertEqual(row['status'],'completed')
        self.assertNotIn('reported_cost',row['evidence'])
        result=await self.req('GET','/work-operations')
        self.assertIsNone(result['items'][0]['runs'][0]['reported_cost'])
        self.assertEqual(result['summary']['cost_coverage'],dict(reported=0,runs=1))
        self.assertIsNone(json.loads((await self.export())[0]['runs'])[0]['reported_cost'])

    async def test_export_neutralizes_formulas_and_quotes_text(self):
        titles=['=HYPERLINK("http://x","a")','普通,"引号"\n=1+1']
        for i,title in enumerate(titles):
            body=dict(key=str(i),title=title,goal='核对',department_id=self.dep,work_type='review',sample='first-item',completion='result')
            row=(await self.req('POST','/work-items',body))['work_item']
            await self.action(await self.action(row,'assign',employee='employee'),'dispatch')
        self.assertEqual({x['title'] for x in await self.export()},{"'"+titles[0],titles[1]})
        for value in ('=1','+1','-1','@SUM(1)','  =1','\t1','\r1','\n1','＝1'):
            self.assertEqual(cell(value),"'"+value)
        self.assertEqual(cell('a=1'),'a=1')


if __name__=='__main__':unittest.main()
