"""No.N+1 HIL HTTP contracts; runtime fixtures expose only public methods."""
import json
import time
import unittest
import httpx
from unittest.mock import patch
from dios_sdk.tasks import ApiError
from dios_workforce.registry import Registry
from dios_workforce.service import create_app
from dios_workforce.runtime_approval import ApprovalClient
import test_work_api as work


class Runtime(work.Runtime):
    def __init__(self):
        super().__init__();self.cancelled=False;self.cancel_calls=0;self.lose_cancel=False;self.item=None
    async def get(self,id):
        return dict(await super().get(id),version=3,cancel_requested=self.cancelled)
    async def cancel(self,id,*,expected_version):
        self.cancel_calls+=1;self.cancelled=True
        if self.lose_cancel:self.lose_cancel=False;raise TimeoutError()
        return await self.get(id)
    async def tools(self,id):return dict(items=[dict(self.item)] if self.item else [],at_limit=False)
    async def tool(self,id,invocation_id):return dict(self.item)

class Approver:
    def __init__(self,runtime):self.runtime=runtime;self.calls=0;self.lose=False;self.denial=None;self.subject='human:reviewer'
    async def identity(self):
        v=await self.runtime.identity();v['principal']=dict(v['principal'],id='human',subject=self.subject,actor=self.subject);return v
    async def tool(self,*args):return dict(self.runtime.item)
    async def decide(self,run,id,version,decision,reason):
        self.calls+=1
        if self.denial:raise ApiError(self.denial,403)
        self.runtime.item.update(version=version+1,approval_state=decision,approver=self.subject,approval_reason=reason,state='prepared' if decision=='approved' else 'denied')
        if self.lose:self.lose=False;raise TimeoutError()
        return dict(self.runtime.item)

class InterventionApiTests(unittest.IsolatedAsyncioTestCase):
    req=work.WorkApiTests.req
    create=work.WorkApiTests.create
    running=work.WorkApiTests.running
    action=work.WorkApiTests.action
    asyncTearDown=work.WorkApiTests.asyncTearDown
    async def asyncSetUp(self):
        await work.WorkApiTests.asyncSetUp(self)
        self.runtime=Runtime();self.approver=Approver(self.runtime)
        self.config['accounts']['approver']={}
        self.config['operators'][0]['runtime_approval']=dict(account='approver',token_file='separate-approver-file')
        await self.restart()
    async def restart(self):
        await self.http.aclose()
        self.http=httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config,client_factory=lambda _:self.runtime,approval_factory=lambda *_:self.approver)),base_url='http://test')
    async def pending(self):
        row=await self.running()
        self.runtime.item=dict(id='call-1',run_id=row['run_id'],attempt_id='attempt-1',session_id='session-1',tool_id='search',arguments_digest='digest',state='awaiting_approval',version=2,approval_state='pending',approver=None,approval_reason='',expires_at=time.time()+100,expired=False,reason=None)
        payload=dict(expected_version=row['version'],round_number=1,invocation_version=2,attempt_id='attempt-1',session_id='session-1',arguments_digest='digest',decision='approved',reason='核实范围')
        return row,payload

    async def test_customer_takeover_lost_response_restart_reply_and_explicit_resume(self):
        row=await self.running();url='/work-items/'+row['id'];req=dict(expected_version=row['version'],key='take-1',reason='客户需补充条件')
        self.runtime.lose_cancel=True
        await self.req('POST',url+'/takeover',req,status=503)
        await self.restart()
        row=(await self.req('GET',url+'/interventions'))['work_item'];self.assertEqual(row['status'],'takeover_pending')
        self.assertEqual(len(self.runtime.runs),1)
        await self.req('POST',url+'/handback',dict(expected_version=row['version'],key='back',goal='补充条件',note='已回复'),status=409)
        await self.req('POST',url+'/takeover',req)
        self.assertEqual(self.runtime.cancel_calls,1)
        self.runtime.state='cancelled'
        result=await self.req('POST',url+'/takeover/reconcile',dict(expected_version=row['version']))
        row=result['work_item'];self.assertEqual(row['status'],'awaiting_human')
        reply=dict(expected_version=row['version'],key='back',goal='按补充条件继续',note='客户确认了条件')
        result=await self.req('POST',url+'/handback',reply);self.assertEqual(result['work_item']['round_number'],2)
        self.assertEqual(result['work_item']['state'],'bound');self.assertEqual(len(self.runtime.runs),1)
        again=await self.req('POST',url+'/handback',reply);self.assertEqual(again['handback_receipt'],result['handback_receipt'])
        await self.req('POST',url+'/handback',dict(reply,note='不同回复'),status=409)
        row=await self.action(result['work_item'],'dispatch');self.assertEqual(len(self.runtime.runs),2)
        history=await self.req('GET',url+'/interventions');self.assertEqual(len(history['rounds']),2)
        self.assertEqual(history['takeovers'][0]['request']['operator'],'admin')
        self.assertEqual([e['details']['operator'] for e in history['events'] if e['kind']=='handed_back'],['admin'])

    async def test_scope_reader_and_stale_work_rejected(self):
        row=await self.running();url='/work-items/'+row['id'];payload=dict(key='take',reason='需要人工',expected_version=row['version'])
        await self.req('GET',url+'/interventions',who='scoped',status=403)
        await self.req('POST',url+'/takeover',payload,who='reader',status=403)
        await self.req('POST',url+'/takeover',payload,who='scoped',status=403)
        await self.req('POST',url+'/takeover',dict(payload,expected_version=1),status=409)
        self.assertEqual(self.runtime.cancel_calls,0)

    async def test_approval_reply_loss_recovers_by_query_without_duplicate_decision(self):
        row,body=await self.pending();url='/work-items/'+row['id'];self.approver.lose=True
        await self.req('POST',url+'/approvals/call-1/decision',body,status=503)
        await self.restart()
        result=await self.req('POST',url+'/approvals/call-1/decision',body)
        self.assertTrue(result['decision_replayed']);self.assertEqual(self.approver.calls,1)
        self.assertEqual(result['approvals'][0]['approval_state'],'approved');self.assertEqual(result['work_item']['state'],'running')
        self.assertEqual(len(self.runtime.runs),1)
        await self.req('POST',url+'/approvals/call-1/decision',dict(body,decision='denied'),status=409)

    async def test_consumed_approval_replay_does_not_reapprove_or_dispatch(self):
        row,body=await self.pending();url='/work-items/'+row['id']+'/approvals/call-1/decision'
        await self.req('POST',url,body)
        self.runtime.item.update(approval_state='consumed',state='succeeded',version=4)
        replay=await self.req('POST',url,body)
        self.assertTrue(replay['decision_replayed']);self.assertEqual(self.approver.calls,1)
        self.assertEqual(replay['approvals'][0]['approval_state'],'consumed')
        await self.req('POST',url,dict(body,decision='denied'),status=409)
        await self.req('POST',url,dict(body,reason='different'),status=409)
        self.assertEqual(self.approver.calls,1)

    async def test_approval_independent_identity_scope_and_binding(self):
        row,body=await self.pending();url='/work-items/'+row['id']+'/approvals/call-1/decision'
        await self.req('POST',url,body,who='reader',status=403)
        await self.req('POST',url,body,who='scoped',status=403)
        await self.req('POST',url,dict(body,session_id='replacement'),status=409)
        await self.req('POST',url,dict(body,arguments_digest='changed'),status=409)
        await self.req('POST',url,dict(body,round_number=2),status=409)
        self.approver.subject=self.runtime.owner['subject']
        await self.req('POST',url,body,status=409);self.approver.subject='human:reviewer'
        del self.config['operators'][0]['runtime_approval']
        await self.req('POST',url,body,status=403)
        self.assertEqual(self.approver.calls,0)

    async def test_runtime_denial_is_not_converted_to_application_approval(self):
        row,body=await self.pending();url='/work-items/'+row['id']
        for reason in ['TOOL_AUTHORIZATION_EXPIRED','APPROVER_FORBIDDEN','TOOL_BINDING_CHANGED']:
            self.approver.denial=reason
            result=await self.req('POST',url+'/approvals/call-1/decision',body,status=502)
            self.assertEqual(result['error'],reason)
        self.assertEqual(self.runtime.item['approval_state'],'pending')
        self.approver.denial=None
        result=await self.req('POST',url+'/approvals/call-1/decision',dict(body,decision='denied'))
        self.assertEqual(result['approvals'][0]['approval_state'],'denied')
        self.assertEqual(result['work_item']['state'],'running')

    async def test_local_history_and_approval_refresh_keep_freshness(self):
        row,body=await self.pending();url='/work-items/'+row['id']
        result=await self.req('POST',url+'/approvals/refresh',dict(expected_version=row['version']))
        self.assertEqual(result['approvals'][0]['arguments_digest'],'digest')
        async def offline(*args):raise TimeoutError()
        self.runtime.tools=offline
        await self.req('POST',url+'/approvals/refresh',dict(expected_version=row['version']),status=503)
        history=await self.req('GET',url+'/interventions')
        self.assertEqual(history['approval_observations'][0]['state'],'unavailable')
        self.assertEqual(len(history['approvals']),1)

    async def test_http_adapter_separates_credentials_and_escapes_resource_ids(self):
        bearer=self.path/'runtime.token';bearer.write_text('bearer-credential');bearer.chmod(0o600)
        approval=self.path/'approval.token';approval.write_text('human-credential');approval.chmod(0o600)
        received=[]
        def handler(req):
            received.append(req)
            return httpx.Response(200,json={'id':'invocation'})
        factory=httpx.AsyncClient
        with patch('dios_workforce.runtime_approval.httpx.AsyncClient',side_effect=lambda **kw:factory(transport=httpx.MockTransport(handler),**kw)):
            value=await ApprovalClient(dict(base_url='http://localhost:13594',token_file=str(bearer)),str(approval)).decide('run/id','call/id',2,'denied','拒绝')
        self.assertEqual(value['id'],'invocation')
        self.assertIn('run%2Fid/tools/call%2Fid/approval',str(received[0].url))
        self.assertEqual(received[0].headers['x-dios-approver-token'],'human-credential')
        self.assertEqual(received[0].headers['authorization'],'Bearer bearer-credential')
        self.assertEqual(json.loads(received[0].content),dict(expected_version=2,decision='denied',reason='拒绝'))
