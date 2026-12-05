"""Customer-facing HIL support. Customer applications own forms and routing."""
import json
from typing import Literal
from fastapi import Depends
from pydantic import Field
from .access import AccessDenied
from .interventions import Interventions
from .registry import check, principal
from .work_api import Board, Version, Rework


class Takeover(Version):
    key: str = Field(min_length=1,max_length=120)
    reason: str = Field(min_length=1,max_length=4000)

class Handback(Rework):
    note: str = Field(min_length=1,max_length=4000)

class Observation(Version):
    round_number: int | None = Field(default=None,ge=1)
    invocation_id: str | None = Field(default=None,min_length=1,max_length=160)

class Approval(Version):
    round_number: int = Field(ge=1)
    invocation_version: int = Field(ge=1)
    attempt_id: str = Field(min_length=1,max_length=160)
    session_id: str = Field(min_length=1,max_length=160)
    arguments_digest: str = Field(min_length=1,max_length=128)
    decision: Literal['approved','denied']
    reason: str = Field(min_length=1,max_length=2000)


def install(router,state,actor,client,config,approval_factory):
    def execution(b,o,id):
        row=b.get(id,True)
        check(row['employee'] is not None,'WORK_EMPLOYEE_REQUIRED')
        b.access.require_employee(o,row['employee'])
        return row,client(o.assignment(row['employee'])['account'])

    def result(b,id):
        return dict(b.detail(id),**Interventions(b.work).history(id))

    @router.get('/work-items/{id}/interventions')
    async def history(id:str,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);b.get(id)
            return result(b,id)

    @router.post('/work-items/{id}/takeover')
    async def takeover(id:str,value:Takeover,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);row,c=execution(b,o,id)
            try:
                await Interventions(b.work).takeover(id,c,c,value.reason,value.key,expected_version=value.expected_version,operator=who)
            except Exception:
                b.observation(id,'TAKEOVER_UNCONFIRMED');raise
            b.observation(id)
            return result(b,id)

    @router.post('/work-items/{id}/takeover/reconcile')
    async def reconcile(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);row,c=execution(b,o,id)
            try:await Interventions(b.work).reconcile(id,c,c,expected_version=value.expected_version,operator=who)
            except Exception:
                b.observation(id,'TAKEOVER_UNCONFIRMED');raise
            b.observation(id)
            return result(b,id)

    @router.post('/work-items/{id}/handback')
    async def handback(id:str,value:Handback,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);row,c=execution(b,o,id);o.eligible(row['employee'])
            receipt=await Interventions(b.work).handback(id,c,c,value.goal,value.note,value.key,expected_version=value.expected_version,operator=who)
            # A reply prepares a new round; dispatch is a separate existing API action.
            return dict(result(b,id),handback_receipt=receipt)

    @router.post('/work-items/{id}/approvals/refresh')
    async def refresh(id:str,value:Observation,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);row,c=execution(b,o,id)
            await Interventions(b.work).sync_approvals(id,c,expected_version=value.expected_version,
                round_number=value.round_number,invocation_id=value.invocation_id)
            return result(b,id)

    @router.post('/work-items/{id}/approvals/{invocation_id}/decision')
    async def decide(id:str,invocation_id:str,value:Approval,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);row,c=execution(b,o,id)
            check(row['version']==value.expected_version,'WORK_ITEM_VERSION_CONFLICT')
            check(row['round_number']==value.round_number and row['state']=='running' and row['run_id'],'APPROVAL_ROUND_NOT_ACTIVE')
            operator=next(x for x in config['operators'] if x['id']==who)
            mapping=operator.get('runtime_approval')
            if not mapping:raise AccessDenied('RUNTIME_APPROVER_NOT_CONFIGURED')
            access.require_account(mapping['account'],config['accounts'])
            approver=approval_factory(config['accounts'][mapping['account']],mapping['token_file'])
            identity=principal(await approver.identity())
            employee=json.loads(r.get(row['employee'])['identity'])
            check(identity['subject'] not in {employee['subject'],employee['actor']},'APPROVER_MUST_BE_INDEPENDENT')
            check(all(identity[k]==employee[k] for k in ('scope','issuer')),'APPROVER_RUNTIME_MISMATCH')
            execution_account=o.assignment(row['employee'])['account']
            check(config['accounts'][mapping['account']].get('base_url')==config['accounts'][execution_account].get('base_url'),'APPROVER_RUNTIME_MISMATCH')
            binding={k:getattr(value,k) for k in ('attempt_id','session_id','arguments_digest')}
            def matching(item):
                check(isinstance(item,dict) and item.get('run_id')==row['run_id'] and item.get('id')==invocation_id,'APPROVAL_RUN_MISMATCH')
                check(all(item.get(k)==v for k,v in binding.items()),'APPROVAL_BINDING_CHANGED')
            current=await approver.tool(row['run_id'],invocation_id);matching(current)
            def same_decision(item):
                return item.get('approval_state') in ({'approved','consumed'} if value.decision=='approved' else {'denied'})
            replay=(same_decision(current) and current.get('approver')==identity['subject']
                    and current.get('approval_reason')==value.reason and current.get('version',0)>=value.invocation_version+1)
            if not replay:
                check(current.get('version')==value.invocation_version,'APPROVAL_VERSION_CONFLICT')
                check(current.get('approval_state')=='pending','APPROVAL_ALREADY_DECIDED')
                b.audit(id,who,'approval-submitted',dict(invocation_id=invocation_id,round_number=value.round_number,**value.model_dump(exclude={'expected_version','round_number'})))
                try:
                    response=await approver.decide(row['run_id'],invocation_id,value.invocation_version,value.decision,value.reason)
                    matching(response)
                    check(same_decision(response) and response.get('approver')==identity['subject'],'APPROVAL_RECEIPT_MISMATCH')
                except Exception:
                    b.audit(id,who,'approval-unconfirmed',dict(invocation_id=invocation_id));raise
            await Interventions(b.work).sync_approvals(id,c,expected_version=row['version'],invocation_id=invocation_id)
            return dict(result(b,id),decision_replayed=replay)
