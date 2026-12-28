"""No.N+1 work records. DiOS owns execution and E2AG through the public SDK."""
import hashlib
import json
import time
from datetime import datetime
from typing import Literal
from fastapi import Depends, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .access import AccessDenied
from .registry import check, digest, encoded, RegistryError
from .workitems import WorkItems
from .groups import WorkGroups

STATUS = {'coordinating':'in_progress','awaiting_group_review':'awaiting_review',
          'group_confirmed':'completed','group_needs_revision':'changes_requested',
          'created':'draft', 'bound':'assigned', 'dispatching':'dispatching',
          'running':'in_progress', 'awaiting_confirmation':'awaiting_review',
          'needs_revision':'changes_requested', 'confirmed':'completed',
          'execution_failed':'execution_failed', 'takeover_pending':'takeover_pending', 'human_owned':'awaiting_human'}

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)

class Create(Strict):
    key: str = Field(min_length=1,max_length=120)
    title: str = Field(min_length=1,max_length=500)
    goal: str = Field(min_length=1,max_length=8000)
    department_id: str = Field(min_length=1,max_length=200)
    work_type: str = Field(min_length=1,max_length=120)
    sample: str = Field(min_length=1,max_length=120)
    completion: Literal['result','manual'] = 'result'
    due_at: str | None = None

    @field_validator('due_at')
    @classmethod
    def deadline(cls,value):
        if value is not None:
            date=datetime.fromisoformat(value.replace('Z','+00:00'))
            if date.tzinfo is None:raise ValueError('Timezone required')
        return value

class Group(Strict):
    key: str = Field(min_length=1,max_length=120)
    title: str = Field(min_length=1,max_length=500)
    goal: str = Field(min_length=1,max_length=8000)
    department_id: str = Field(min_length=1,max_length=200)
    children: list[str] = Field(min_length=2,max_length=16)

class Version(Strict):
    expected_version: int = Field(ge=1)

class Bind(Version):
    employee: str = Field(min_length=1,max_length=200)

class Decision(Version):
    decision: Literal['accept','reject']
    note: str = Field(min_length=1,max_length=4000)

class Rework(Version):
    key: str = Field(min_length=1,max_length=120)
    goal: str = Field(min_length=1,max_length=8000)

class ApplicationWork(WorkItems):
    require_result_artifact = True
    # Constructed only inside the authenticated, serialized application handler.
    async def reviewer(self,row,client):
        check(row['reviewer'] is None and self.db.execute(
            'SELECT 1 FROM non1_work_metadata WHERE work_id=?',(row['id'],)).fetchone(),
            'LEGACY_WORK_READ_ONLY')
        actor=self.registry.get(row['employee'])
        from .registry import principal
        check(principal(await client.identity())==json.loads(actor['identity']),'EMPLOYEE_IDENTITY_MISMATCH')

class Board:
    def __init__(self,r,o,access):
        self.r,self.o,self.access=r,o,access
        self.work=ApplicationWork(r)
        r.db.execute("""CREATE TABLE IF NOT EXISTS non1_work_metadata (
            work_id TEXT PRIMARY KEY,department_id TEXT NOT NULL,created_by TEXT NOT NULL,
            request TEXT NOT NULL,completion TEXT NOT NULL,due_at TEXT,created_at REAL NOT NULL,
            observed_at REAL,observation_error TEXT,observation_attempted_at REAL)""")
        r.db.commit()

    def metadata(self,id):
        row=self.r.db.execute('SELECT * FROM non1_work_metadata WHERE work_id=?',(id,)).fetchone()
        return dict(row) if row else None

    def department(self,view):
        if view['metadata']:return view['metadata']['department_id']
        row=self.r.db.execute('SELECT department_id FROM non1_assignments WHERE employee=?',(view['employee'],)).fetchone()
        return row[0] if row else None


    def selected(self,q,status,employee,department_id):
        # Same visibility and filter semantics as GET /work-items.
        for x in self.r.db.execute('SELECT id FROM work_items ORDER BY rowid DESC'):
            row=self.work.get(x[0])
            if not self.visible(row):continue
            view=self.view(row)
            if q and q.casefold() not in (row['specification']['title']+' '+row['id']).casefold():continue
            if status and view['status']!=status:continue
            if employee and row['employee']!=employee:continue
            if department_id and self.department(view)!=department_id:continue
            yield view


    def visible(self,row):
        meta=self.metadata(row['id'])
        assignment=self.r.db.execute('SELECT department_id FROM non1_assignments WHERE employee=?',(row['employee'],)).fetchone()
        department=meta['department_id'] if meta else assignment[0] if assignment else None
        return self.access.allows(department)

    def get(self,id,write=False):
        row=self.work.get(id)
        if not self.visible(row):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
        if write:check(self.metadata(id) is not None and row['reviewer'] is None,'LEGACY_WORK_READ_ONLY')
        return row

    def view(self,row):
        meta=self.metadata(row['id'])
        return dict(row,status=STATUS.get(row['state'],'unknown'),raw_state=row['state'],
            metadata={k:v for k,v in meta.items() if k!='request'} if meta else None,
            read_only=meta is None or row['reviewer'] is not None or not self.access.can_manage(meta['department_id']))

    def detail(self,id):
        row=self.get(id)
        rounds=[json.loads(x[0]) for x in self.r.db.execute('SELECT snapshot FROM work_rounds WHERE work_id=? ORDER BY round_number',(id,))]
        events=[dict(x,details=json.loads(x['details'])) for x in self.r.db.execute('SELECT * FROM work_events WHERE work_id=? ORDER BY sequence',(id,))]
        # Related work is exposed only when the caller can read that record too.
        links=[]
        for x in self.r.db.execute('SELECT parent_id,child_id FROM work_children WHERE parent_id=? OR child_id=? ORDER BY position',(id,id)):
            related=x['child_id'] if x['parent_id']==id else x['parent_id']
            item=self.work.get(related)
            if self.visible(item):
                links.append(dict(id=related,relation='child' if x['parent_id']==id else 'parent',
                                  title=item['specification']['title'],employee=item['employee'],
                                  round_number=item['round_number'],status=STATUS.get(item['state'],'unknown')))
        for x in self.r.db.execute('SELECT source_id,compensation_id FROM work_compensations WHERE source_id=? OR compensation_id=?',(id,id)):
            related=x['compensation_id'] if x['source_id']==id else x['source_id']
            if self.visible(self.work.get(related)):links.append(dict(id=related,relation='compensation' if x['source_id']==id else 'source'))
        return dict(work_item=self.view(row),rounds=[dict(x,status=STATUS.get(x['state'],'unknown'),raw_state=x['state']) for x in rounds+[row]],events=events,relations=links)

    def audit(self,id,who,action,details=None):
        with self.r.db:
            self.o.audit(who,'work.'+action,id,details or {})
            self.work.event(id,'application.'+action,dict(actor=who,**(details or {})))

    def observation(self,id,error=None):
        now=time.time()
        with self.r.db:
            self.r.db.execute('UPDATE non1_work_metadata SET observation_error=?,observation_attempted_at=? WHERE work_id=?',(error,now,id))
            if error is None:self.r.db.execute('UPDATE non1_work_metadata SET observed_at=? WHERE work_id=?',(now,id))

    async def complete(self,row,c,decision,note,who,version,automatic=False):
        await self.work.reviewer(row,c)
        value=dict(decision=decision,note=note,actor=who,mode='result' if automatic else 'manual')
        if row['decision'] is not None:
            check(row['decision']==value and row['version'] in (version,version+1),'DECISION_CONFLICT')
            return
        check(row['version']==version,'WORK_ITEM_VERSION_CONFLICT')
        check(row['state']=='awaiting_confirmation','WORK_ITEM_NOT_READY_FOR_CONFIRMATION')
        _,evidence=await self.work.evidence(row,c)
        check(evidence is not None and evidence==row['evidence'],'REVIEW_EVIDENCE_CHANGED')
        with self.r.db:
            self.r.db.execute('UPDATE work_items SET state=?,decision=?,version=version+1 WHERE id=?',
                ('confirmed' if decision=='accept' else 'needs_revision',encoded(value),row['id']))
            self.work.event(row['id'],'completion_condition_met' if automatic else 'human_decision',dict(value,evidence_digest=digest(evidence)))


def install(router,state,actor,client):
    @router.get('/work-items')
    async def listing(q:str=Query('',max_length=500),status:str='',employee:str='',department_id:str='',
                      offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access)
            # Work history stays local; listing never contacts or dispatches DiOS.
            rows=list(b.selected(q,status,employee,department_id))
            return dict(items=rows[offset:offset+limit],total=len(rows),offset=offset,limit=limit)

    @router.post('/work-items')
    async def create(value:Create,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_department(value.department_id);o.active('departments',value.department_id)
            b=Board(r,o,access);id='work-'+digest([who,value.key])[:32]
            old=b.metadata(id);request=encoded(value.model_dump())
            if old:
                b.get(id,True);check(old['request']==request,'WORK_ITEM_IDEMPOTENCY_CONFLICT')
                return b.detail(id)
            await b.work.create(id,value.title,value.work_type,value.sample,value.goal)
            with r.db:
                r.db.execute('INSERT INTO non1_work_metadata(work_id,department_id,created_by,request,completion,due_at,created_at) VALUES (?,?,?,?,?,?,?)',
                    (id,value.department_id,who,request,value.completion,value.due_at,time.time()))
                o.audit(who,'work.created',id,value.model_dump(exclude={'key'}))
            return b.detail(id)

    @router.get('/work-items/{id}')
    async def detail(id:str,who=Depends(actor)):
        async with state(who) as (r,o,access):return Board(r,o,access).detail(id)

    @router.post('/work-groups')
    async def group(value:Group,who=Depends(actor)):
        async with state(who) as (r,o,access):
            dep=value.department_id
            access.require_department(dep);o.active('departments',dep)
            b=Board(r,o,access);groups=WorkGroups(b.work)
            parent='group-'+digest([who,value.key])[:32]
            old=b.metadata(parent);request=encoded(value.model_dump())
            if old:
                b.get(parent,True);check(old['request']==request,'WORK_ITEM_IDEMPOTENCY_CONFLICT')
                return b.detail(parent)
            check(len(set(value.children))==len(value.children),'INVALID_CHILD_SET')
            for child in value.children:
                row=b.get(child,True)
                check(b.metadata(child)['department_id']==dep and row['employee'] and
                      o.eligible(row['employee'])['department_id']==dep,'WORK_DEPARTMENT_MISMATCH')
                access.require_employee(o,row['employee'])
            plan=groups.plan(value.children,1,None)
            with r.db:
                spec=encoded(dict(title=value.title,goal=value.goal))
                r.db.execute("INSERT INTO work_items(id,specification,reviewer,state,version) VALUES (?,?,'null','group_draft',1)",(parent,spec))
                r.db.execute('INSERT INTO work_groups VALUES (?,NULL)',(parent,))
                r.db.execute('INSERT INTO non1_work_metadata(work_id,department_id,created_by,request,completion,created_at) VALUES (?,?,?,?,?,?)',
                             (parent,dep,who,request,'manual',time.time()))
                groups.attach(parent,plan,actor=who)
                o.audit(who,'work.group_created',parent,dict(children=value.children))
            return b.detail(parent)

    @router.post('/work-items/{id}/assign')
    async def assign(id:str,value:Bind,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);b.get(id,True);access.require_employee(o,value.employee)
            a=o.eligible(value.employee)
            check(a['department_id']==b.metadata(id)['department_id'],'WORK_DEPARTMENT_MISMATCH')
            b.work.bind(id,value.employee,expected_version=value.expected_version)
            b.audit(id,who,'assigned',dict(employee=value.employee))
            return b.detail(id)

    def execution(b,o,id):
        row=b.get(id,True);check(row['employee'] is not None,'WORK_EMPLOYEE_REQUIRED')
        b.access.require_employee(o,row['employee'])
        # The SDK still enforces DiOS authorization. No app role grants an execution permission.
        return row,client(o.assignment(row['employee'])['account'])

    def review_group(b,parent,who):
        # The application authorizes the human. Each child keeps its own DiOS identity.
        class Review(ApplicationWork):
            async def reviewer(self,row,operator):
                check(row['id']==parent and operator==who,'REVIEWER_IDENTITY_MISMATCH')
                b.get(parent,True)
                b.access.require_department(b.metadata(parent)['department_id'])
                return who

            async def evidence(self,child,operator):
                row,c=execution(b,b.o,child['id'])
                dep=b.metadata(parent)['department_id']
                check(b.metadata(row['id'])['department_id']==dep and
                      b.o.assignment(row['employee'])['department_id']==dep,'WORK_DEPARTMENT_MISMATCH')
                await b.work.reviewer(row,c)
                return await b.work.evidence(row,c)
        return WorkGroups(Review(b.r))

    @router.post('/work-items/{id}/collect')
    async def collect(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);b.get(id,True)
            await review_group(b,id,who).collect(id,who,expected_version=value.expected_version)
            b.observation(id)
            return b.detail(id)

    @router.post('/work-items/{id}/dispatch')
    async def dispatch(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);row,c=execution(b,o,id);o.eligible(row['employee'])
            if row['state']=='running' and row['run_id'] and row['version']==value.expected_version+1:return b.detail(id)
            from .knowledge import Knowledge
            from .knowledge_index import work_sources
            check(row['version']==value.expected_version,'WORK_ITEM_VERSION_CONFLICT')
            # An accepted Run keeps its submitted scope; nothing new is sent.
            sources = () if row['run_id'] else await work_sources(Knowledge(r,o,access), row, b.metadata(id)['department_id'], c)
            await b.work.dispatch(id,c,expected_version=value.expected_version,knowledge_sources=sources)
            b.audit(id,who,'dispatched');return b.detail(id)

    @router.post('/work-items/{id}/refresh')
    async def refresh(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);row,c=execution(b,o,id)
            check(row['version']==value.expected_version,'WORK_ITEM_VERSION_CONFLICT')
            check(row['state'] in ('running','awaiting_confirmation','execution_failed','confirmed'),'WORK_ITEM_NOT_OBSERVABLE')
            try:
                if row['state']=='confirmed':
                    # Late settlements must never reopen work or replace accepted evidence.
                    await b.work.reviewer(row,c)
                    run=await c.get(row['run_id'])
                    check(run['id']==row['run_id'],'RUN_IDENTITY_MISMATCH')
                    check(run['state']=='succeeded','WORK_ITEM_NOT_OBSERVABLE')
                    b.work.record_observation(row,run,row['state'],row['evidence'])
                else:
                    row=await b.work.observe(id,c,expected_version=value.expected_version)
                if row['state']=='awaiting_confirmation' and b.metadata(id)['completion']=='result':
                    await b.complete(row,c,'accept','Verified result','completion-policy',row['version'],automatic=True)
            except Exception as e:
                # Preserve the last verified business state and record freshness separately.
                b.observation(id,str(e) if isinstance(e,RegistryError) else 'UPSTREAM_UNCONFIRMED')
                raise
            b.observation(id);return b.detail(id)

    @router.post('/work-items/{id}/confirm')
    async def confirm(id:str,value:Decision,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);b.get(id,True)
            if r.db.execute('SELECT 1 FROM work_groups WHERE parent_id=?',(id,)).fetchone():
                await review_group(b,id,who).confirm(id,who,value.decision,value.note,expected_version=value.expected_version)
                return b.detail(id)
            row,c=execution(b,o,id)
            check(b.metadata(id)['completion']=='manual','MANUAL_CONFIRMATION_NOT_REQUIRED')
            await b.complete(row,c,value.decision,value.note,who,value.expected_version)
            return b.detail(id)

    @router.post('/work-items/{id}/rework')
    async def rework(id:str,value:Rework,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);row,c=execution(b,o,id);o.eligible(row['employee'])
            await b.work.rework(id,c,c,value.goal,value.key,expected_version=value.expected_version)
            b.audit(id,who,'rework-requested');return b.detail(id)

    @router.post('/work-items/{id}/retry')
    async def retry(id:str,value:Rework,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access);row,c=execution(b,o,id);o.eligible(row['employee'])
            await b.work.rework(id,c,c,value.goal,value.key,expected_version=value.expected_version,retry_failed=True)
            b.audit(id,who,'retry-requested');return b.detail(id)

    async def authorized_round(who,id,number):
        async with state(who) as (r,o,access):
            history=Board(r,o,access).detail(id)
            row=next((x for x in history['rounds'] if x['round_number']==number),None)
            check(row is not None,'WORK_ROUND_NOT_FOUND')
            access.require_employee(o,row['employee'])
            return row,o.assignment(row['employee'])['account']

    async def verified_artifact(who,id,number,artifact_id=None):
        row,account=await authorized_round(who,id,number)
        c=client(account)
        if artifact_id is None:
            check(row.get('evidence') and row['run_id'],'RESULT_EVIDENCE_REQUIRED')
            run=await c.get(row['run_id'])
            check(run['id']==row['run_id'],'RUN_IDENTITY_MISMATCH')
            results=[x for x in run['artifacts'] if x['kind']=='result']
            check(run['state']=='succeeded' and len(results)==1,'RESULT_EVIDENCE_REQUIRED')
            artifact_id=results[0]['id']
        ref=next((x for x in (row.get('evidence') or {}).get('artifacts',[]) if x['id']==artifact_id),None)
        check(ref is not None,'WORK_ARTIFACT_NOT_FOUND')
        blob=await c.artifact(row['run_id'],artifact_id)
        check(len(blob)==ref['size'] and hashlib.sha256(blob).hexdigest()==ref['digest'],'ARTIFACT_INTEGRITY_FAILED')
        # Network reads run outside the registry lock. Check access and binding again before delivery.
        current,bound=await authorized_round(who,id,number)
        check(account==bound and all(current[k]==row[k] for k in ('employee','run_id','evidence')),'WORK_ITEM_VERSION_CONFLICT')
        return blob

    @router.get('/work-items/{id}/rounds/{number}/answer')
    async def answer(id:str,number:int,who=Depends(actor)):
        blob=await verified_artifact(who,id,number)
        try:
            result=json.loads(blob.decode('utf-8'))
        except (ValueError,RecursionError):
            result=None
        summary=result.get('summary') if isinstance(result,dict) else None
        return JSONResponse({'summary':summary if isinstance(summary,str) and summary.strip() else None},
                            headers={'Cache-Control':'no-store'})

    @router.get('/work-items/{id}/rounds/{number}/artifacts/{artifact_id}')
    async def artifact(id:str,number:int,artifact_id:str,who=Depends(actor)):
        blob=await verified_artifact(who,id,number,artifact_id)
        return Response(blob,media_type='application/octet-stream',headers={'Content-Disposition':'attachment; filename="result.bin"','Cache-Control':'no-store'})
