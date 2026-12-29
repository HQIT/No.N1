"""Independent authenticated No.N1 API. DiOS accessed only via the public DiOS SDK."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import time
import httpx
from fastapi import APIRouter, FastAPI, Request, HTTPException, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from dios_sdk import WorkloadError
from .cli import Client, Admin, load
from .registry import Registry, RegistryError, check, encoded, principal, validate
from .organization import Organization
from .access import Access, AccessDenied
from .authorization import Authorization, directory_member
from . import external_access
from .runtime_approval import ApprovalClient

class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
class OrganizationSettings(Strict):
    name: str=Field(min_length=1,max_length=120)
    expected_version: int=Field(ge=0)

class Department(Strict):
    name: str=Field(min_length=1,max_length=120)
    parent_id: str|None=None
    leader_id: str|None=None
    active: bool=True
    expected_version: int=Field(default=0,ge=0)
class Membership(Strict):
    department_id: str
    position: str=Field(default="",max_length=120)

class Member(Strict):
    memberships: list[Membership]|None=Field(default=None,min_length=1,max_length=100)
    name: str=Field(min_length=1,max_length=120)
    department_id: str
    active: bool=True
    expected_version: int=Field(default=0,ge=0)
class EmployeeDraft(Strict):
    job_id: str|None=None
    key: str=Field(min_length=1,max_length=120,pattern=r"^[a-zA-Z0-9._-]+$")
    name: str=Field(min_length=1,max_length=120)
    role: str=Field(min_length=1,max_length=200)
    responsibilities: str=Field(min_length=1,max_length=2000)
    department_id: str|None=None
    expected_outputs: list[str]=Field(default_factory=list,max_length=20)
    prerequisites: list[str]=Field(default_factory=list,max_length=20)
    expected_version: int=Field(default=0,ge=0)

class Employee(Strict):
    job_id: str|None=None
    template_version: str|None=None
    draft_version: int|None=Field(default=None,ge=1)
    key: str=Field(min_length=1,max_length=120,pattern=r"^[a-zA-Z0-9._-]+$")
    name: str=Field(min_length=1,max_length=120)
    department_id: str
    owner_id: str|None=None
    template: str
    account: str
class Version(Strict):
    expected_version: int=Field(ge=1)
class Run(Strict):
    work_type: str
    sample: str
    goal: str=Field(min_length=1,max_length=4000)
    key: str=Field(min_length=1,max_length=120,pattern=r'^[a-zA-Z0-9._-]+$')


def create_app(config, *, client_factory=Client, admin_factory=Admin, approval_factory=ApprovalClient, semantic=None):
    from .jobs import Jobs
    app=FastAPI(title='No.N1', docs_url=None, redoc_url=None, openapi_url=None)
    router=APIRouter()
    lock=asyncio.Lock()
    operators=config['operators']
    check(operators and all(x['role'] in ('admin','reader') for x in operators),'INVALID_OPERATORS')
    check(len({x['id'] for x in operators}) == len(operators), 'DUPLICATE_OPERATOR')
    for operator in operators:
        Access(operator)
        approval=operator.get('runtime_approval')
        check(approval is None or (isinstance(approval,dict) and set(approval)=={'account','token_file'}
              and all(isinstance(v,str) and v for v in approval.values()) and approval['account'] in config['accounts']),
              'INVALID_RUNTIME_APPROVER_MAPPING')
        binding=operator.get('directory_binding')
        check(binding is None or (isinstance(binding,dict) and set(binding)=={'source','resource_id'}
              and all(isinstance(v,str) and v for v in binding.values())), 'INVALID_DIRECTORY_BINDING')
        check(operator.get('token_file') or (config.get('oidc') and operator.get('oidc_subject')), 'OPERATOR_AUTH_REQUIRED')
        if operator.get('token_file'):
            check(len(load(operator['token_file'],private=True).strip())>=32,'OPERATOR_TOKEN_TOO_SHORT')

    mode=config.get('authorization_mode','local')
    check(mode in ('local','external'), 'INVALID_AUTHORIZATION_MODE')
    external=external_access.service_settings(config) if mode=='external' else None
    oidc = None
    if config.get('oidc'):
        from .oidc import OIDCLogin
        oidc = OIDCLogin(config)
        oidc.mount(app)
    else:
        @app.get('/api/v1/auth/session')
        async def auth_mode():
            return dict(enabled=False, authenticated=False)

    @app.middleware('http')
    async def boundary(request,call_next):
        if request.method not in ('GET','HEAD'):
            origin=request.headers.get('origin')
            allowed_origins = config.get('allowed_origins', []) + ([oidc.public_url] if oidc else [])
            if origin and origin not in allowed_origins:
                return JSONResponse({'error':'ORIGIN_DENIED'},status_code=403)
            if request.headers.get('content-type','').split(';')[0] != 'application/json':
                return JSONResponse({'error':'JSON_REQUIRED'},status_code=415)
            data=bytearray()
            async for chunk in request.stream():
                data.extend(chunk)
                if len(data)>65536:return JSONResponse({'error':'BODY_TOO_LARGE'},status_code=413)
            request._body=bytes(data)
        response=await call_next(request)
        response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        return response

    async def directory_actor(operator):
        binding=operator.get('directory_binding')
        if binding:
            async with lock:
                r=Registry(config['state_dir'])
                try:
                    Organization(r)
                    if not directory_member(r.db,binding):raise HTTPException(401,'ACCOUNT_NOT_AUTHORIZED')
                finally:r.close()
        return operator['id']

    class Caller(str):
        def __new__(cls,id,write,session=False):
            value=str.__new__(cls,id);value.write=write;value.session=session;return value

    async def actor(request:Request):
        auth=request.headers.get('authorization','')
        if not auth and oidc:
            operator, _ = await oidc.authenticate(request)
            return Caller(await directory_actor(operator),request.method not in ('GET','HEAD'),session=True)
        if mode=='external':raise HTTPException(401,'OIDC_SESSION_REQUIRED')
        supplied=auth[7:] if auth.startswith('Bearer ') else ''
        for operator in operators:
            if not operator.get('token_file') or not operator.get('enabled', True):continue
            expected=load(operator['token_file'],private=True).decode().strip()
            if supplied and hmac.compare_digest(hashlib.sha256(supplied.encode()).digest(),hashlib.sha256(expected.encode()).digest()):
                    return Caller(await directory_actor(operator),request.method not in ('GET','HEAD'))
        raise HTTPException(401,'AUTHENTICATION_REQUIRED')

    from dios_directory.mapping import MappingError
    from dios_directory.scim import SyncError
    from .directory import Directory, read_source, source_config

    @app.exception_handler(MappingError)
    async def directory_error(request, exc):
        retry = getattr(exc, 'retry_after', 0)
        status = 503 if isinstance(exc, SyncError) and str(exc) in ('SCIM_UNAVAILABLE', 'SCIM_RATE_LIMITED') else 409
        return JSONResponse({'error':str(exc), 'retry_after':retry}, status_code=status,
                            headers={'Retry-After':str(int(retry))} if retry else {})

    @app.exception_handler(external_access.AccessUnavailable)
    async def access_unavailable(request,exc):return JSONResponse({'error':'ACCESS_SERVICE_UNAVAILABLE'},status_code=503)

    @app.exception_handler(AccessDenied)
    async def denied(request,exc):return JSONResponse({'error':str(exc)},status_code=403)

    @app.exception_handler(RegistryError)
    async def invalid(request,exc):return JSONResponse({'error':str(exc)},status_code=409)
    @app.exception_handler(WorkloadError)
    async def upstream(request,exc):return JSONResponse({'error':exc.code},status_code=502)
    @app.exception_handler(TimeoutError)
    async def timeout(request,exc):return JSONResponse({'error':'UPSTREAM_UNCONFIRMED'},status_code=503)
    @app.exception_handler(OSError)
    async def unavailable(request,exc):return JSONResponse({'error':'SERVICE_UNAVAILABLE'},status_code=503)

    @asynccontextmanager
    async def registry_state(require_initialized):
        async with lock:
            r=Registry(config['state_dir'])
            try:
                organization=Organization(r)
                Jobs(organization)
                root=organization.root(config.get('organization'))
                if require_initialized:check(root is not None, 'ORGANIZATION_SETUP_REQUIRED')
                yield r,organization,Authorization(organization)
            finally:r.close()

    @asynccontextmanager
    async def state(who, require_initialized=True):
        operator=next(x for x in operators if x['id']==who)
        if mode=='external':
            async with registry_state(require_initialized) as (_,_,authorization):
                scope=external_access.external_scope(authorization,operator)
            # No network calls while holding the registry lock. Recheck before using a decision.
            effective=await external_access.resolve(external,oidc.issuer,operator,scope[1])
        async with registry_state(require_initialized) as (r,organization,authorization):
            if mode=='external':
                if scope!=external_access.external_scope(authorization,operator):raise AccessDenied('MEMBER_SCOPE_CHANGED')
            else:
                effective=authorization.resolve(operator)
            if 'permission_sources' in effective and effective.get('department_ids')==[]:raise AccessDenied('NO_APPLICATION_ACCESS')
            writing=getattr(who,'write',False)
            if writing and effective['role']!='admin':raise AccessDenied('ADMIN_REQUIRED')
            yield r,organization,Access(effective,write=writing)

    def client(account):
        check(account in config['accounts'],'ACCOUNT_NOT_AVAILABLE')
        return client_factory(config['accounts'][account])

    @router.get('/state')
    async def snapshot(who=Depends(actor)):
        async with state(who, require_initialized=False) as (r,o,access):
            used={x['account'] for x in o.rows('assignments')}
            all_departments=[x for x in o.rows('departments') if access.allows(x['id'])]
            departments=[x for x in all_departments if not x['deleted_at']]
            all_members=[access.member_view(o,x) for x in o.rows('members') if access.visible_member(x)]
            members=[x for x in all_members if not x['deleted_at']]
            ownership={r['local_id']:r['source'] for r in o.db.execute('SELECT * FROM non1_directory_ownership')}
            for row in departments+members:
                row['directory_source']=ownership.get(row['id'])
                if row['id'] in ownership:row['can_edit']=False
            visible_departments={x['id'] for x in departments};visible_members={x['id'] for x in members}
            for department in departments:
                department['can_manage']=access.can_manage(department['id'])
                if department['parent_id'] not in visible_departments:department['parent_id']=None
                if department['leader_id'] not in visible_members:department['leader_id']=None
            employees=[x for x in o.employees() if access.allows(x['assignment']['department_id'])]
            for employee in employees:employee['can_manage']=access.can_manage(employee['assignment']['department_id'])
            employee_ids=[x['id'] for x in employees]
            root=o.root()
            return dict(organization=root['name'] if root else '',organization_root=root,actor=who,role=access.role,
                access=dict(department_ids=access.departments,write_department_ids=access.write_departments,manage_hierarchy=access.manage_hierarchy,sources=access.sources),
                departments=departments,members=members,employees=employees,
                employee_drafts=[d for d in o.employee_drafts() if (access.departments is None if d['department_id'] is None else access.allows(d['department_id']))],
                deleted_departments=[dict(x,parent_id=x['parent_id'] if access.allows(x['parent_id']) else None,leader_id=None) for x in all_departments if x['deleted_at']] if access.manage_hierarchy else [],
                deleted_members=[x for x in all_members if x['deleted_at']] if access.role=='admin' else [],
                jobs=Jobs(o).all(),templates=Jobs(o).templates(config['templates']),
                accounts=[k for k in access.available_accounts(config['accounts']) if k not in used],
                work=o.work(employee_ids),work_total=o.work_count(employee_ids))

    @router.get('/directory/sources')
    async def directory_sources(who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            d=Directory(o)
            return [dict(id=k,name=v.get('name',k),history=d.history(k)) for k,v in config.get('directory_sources',{}).items()]

    @router.post('/directory/{source}/preview')
    async def directory_preview(source:str,who=Depends(actor)):
        async with state(who) as (_,o,access):access.require_hierarchy()
        cfg=source_config(config,source)
        snapshot=await read_source(config,source)
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            return Directory(o).preview(source,cfg,snapshot,who)

    @router.get('/directory/plans/{id}')
    async def directory_plan(id:str,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            return Directory(o).get(id)

    @router.post('/directory/plans/{id}/apply')
    async def directory_apply(id:str,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            plan=Directory(o).get(id)
            if plan['status']=='applied':return plan
        cfg=source_config(config,plan['source'])
        snapshot=await read_source(config,plan['source'])
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            return Directory(o).apply(id,cfg,snapshot,who)

    @router.put('/organization')
    async def organization_settings(value:OrganizationSettings,who=Depends(actor)):
        async with state(who, require_initialized=False) as (_,o,access):
            access.require_hierarchy()
            return o.save_root(value.name,value.expected_version,who)

    @router.post('/departments')
    async def department(value:Department,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            return o.save_department(value.model_dump(),who)
    @router.put('/departments/{id}')
    async def department_update(id:str,value:Department,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            return o.save_department(value.model_dump(),who,id)
    @router.post('/members')
    async def member(value:Member,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_department(value.department_id)
            for membership in value.memberships or []:access.require_department(membership.department_id)
            return o.save_member(value.model_dump(),who)
    @router.put('/members/{id}')
    async def member_update(id:str,value:Member,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_member_write(o,id)
            access.require_department(value.department_id)
            for membership in value.memberships or []:access.require_department(membership.department_id)
            return o.save_member(value.model_dump(),who,id)

    @router.delete('/departments/{id}')
    async def delete_department(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            return o.delete('departments',id,value.expected_version,who)

    @router.post('/departments/{id}/restore')
    async def restore_department(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            return o.restore('departments',id,value.expected_version,who)

    @router.delete('/members/{id}')
    async def delete_member(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_member_write(o,id)
            return o.delete('members',id,value.expected_version,who)

    @router.post('/members/{id}/restore')
    async def restore_member(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_member_write(o,id)
            return o.restore('members',id,value.expected_version,who)

    @router.post('/employee-drafts')
    async def employee_draft(value:EmployeeDraft,who=Depends(actor)):
        async with state(who) as (_,o,access):
            id='employee-'+hashlib.sha256(value.key.encode()).hexdigest()[:32]
            old=o.employee_draft(id)
            for department in [value.department_id]+([old['department_id']] if old else []):
                if department is None:access.require_hierarchy()
                else:access.require_department(department)
            if value.department_id:o.active('departments',value.department_id)
            if old and 'job_id' not in value.model_fields_set:value=value.model_copy(update={'job_id':old.get('job_id')})
            Jobs(o).check(value.job_id,old.get('job_id') if old else None)
            return o.save_employee_draft(id,value.model_dump(),who)

    @router.post('/employees')
    async def employee(value:Employee,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_department(value.department_id)
            if value.owner_id:access.require_member(o,value.owner_id)
            access.require_account(value.account,config['accounts'])
            o.active('departments',value.department_id)
            if value.owner_id:o.active('members',value.owner_id)
            id='employee-'+hashlib.sha256(value.key.encode()).hexdigest()[:32]
            template=Jobs(o).template(value.template,config['templates'])
            template_digest=hashlib.sha256(encoded(template).encode()).hexdigest()
            check(value.template_version is None or value.template_version==template_digest,'TEMPLATE_VERSION_CONFLICT')
            prepared=o.employee_draft(id)
            if prepared:
                check(not prepared['deleted_at'],'EMPLOYEE_DELETED')
                if prepared['department_id'] is None:access.require_hierarchy()
                else:access.require_department(prepared['department_id'])
                check(value.draft_version==prepared['version'],'EMPLOYEE_VERSION_CONFLICT')
                check(prepared['department_id'] in (None,value.department_id),'DEPARTMENT_ACCESS_DENIED')
            job_id=value.job_id if 'job_id' in value.model_fields_set else (prepared.get('job_id') if prepared else template.get('job_id'))
            Jobs(o).check(job_id)
            check(not template.get('job_id') or template['job_id']==job_id,'TEMPLATE_JOB_MISMATCH')
            overrides=dict(name=value.name,owner=value.owner_id,audience=value.department_id,job_id=job_id)
            if prepared:overrides.update(role=prepared['role'],responsibilities=prepared['responsibilities'])
            identity=principal(await client(value.account).identity())
            tid=value.template+'-'+hashlib.sha256(encoded(template).encode()).hexdigest()[:12]
            definition=dict(template,**overrides)
            previous=r.db.execute('SELECT * FROM employees WHERE id=?',(id,)).fetchone()
            if previous:
                previous_definition=r.revision(id,1)
                previous_definition.setdefault('job_id',None)
                check(json.loads(previous['identity'])==identity and previous_definition==definition,'IDEMPOTENCY_CONFLICT')
                assigned=r.db.execute('SELECT * FROM non1_assignments WHERE employee=?',(id,)).fetchone()
                if assigned:
                    check(assigned['account']==value.account and assigned['department_id']==value.department_id and assigned['owner_id']==(value.owner_id or ''),'IDEMPOTENCY_CONFLICT')
                    return dict(r.get(id),assignment=dict(assigned))
            else:
                check(not r.db.execute('SELECT 1 FROM non1_assignments WHERE account=?',(value.account,)).fetchone(),'ACCOUNT_ALREADY_ASSIGNED')
                r.template(tid,1,template)
                r.revise(id,tid,1,overrides,expected_version=0,identity=identity)
            # A retry with the same key repairs a crash between registry creation and organization linkage.
            with r.db:
                r.db.execute('INSERT INTO non1_assignments VALUES (?,?,?,?)',(id,value.department_id,value.owner_id or '',value.account))
                o.audit(who,'employee.created',id,value.model_dump())
            return dict(r.get(id),assignment=o.assignment(id))

    @router.get('/employees/{id}')
    async def employee_detail(id:str,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_employee(o,id)
            o.assignment(id)
            return dict(r.history(id),requests=[dict(x) for x in r.db.execute('SELECT * FROM non1_requests WHERE employee=? ORDER BY rowid',(id,))])

    @router.get('/employees/{id}/inputs')
    async def inputs(id:str,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_employee(o,id)
            c=client(o.eligible(id)['account'])
            return await c.inputs()

    @router.post('/employees/{id}/trial')
    async def trial(id:str,value:Run,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_employee(o,id)
            a=o.eligible(id);row=r.get(id);check(row['state'] in ('draft','active'),'EMPLOYEE_NOT_ACTIVE')
            c=client(a['account']);definition=r.revision(id,row['draft'])
            await validate(definition,c,json.loads(row['identity']))
            check(value.work_type in definition['bindings'],'WORK_TYPE_UNAVAILABLE')
            payload=value.model_dump();key='trial:'+id+':'+value.key
            old=r.db.execute('SELECT * FROM non1_requests WHERE key=?',(key,)).fetchone()
            if old:
                check(old['request']==encoded(payload) and old['revision']==row['draft'],'IDEMPOTENCY_CONFLICT')
                if old['run_id']:return dict(old)
            else:
                with r.db:
                    r.db.execute('INSERT INTO non1_requests(key,employee,revision,kind,request) VALUES (?,?,?,?,?)',(key,id,row['draft'],'trial',encoded(payload)))
                    o.audit(who,'trial.requested',id,dict(key=key,revision=row['draft']))
            binding=definition['bindings'][value.work_type]
            run=await c.submit(profile_id=binding['profile_id'],sample_id=value.sample,goal=value.goal,
                idempotency_key='trial-'+hashlib.sha256(key.encode()).hexdigest(),expected_profile_digest=binding['profile_digest'])
            with r.db:r.db.execute('UPDATE non1_requests SET run_id=? WHERE key=?',(run['id'],key))
            return dict(run_id=run['id'],key=key)

    async def observe(r,o,id,run_id):
        a=o.assignment(id)
        linked=r.db.execute('SELECT 1 FROM non1_requests WHERE employee=? AND run_id=?',(id,run_id)).fetchone()
        check(linked,'RUN_NOT_LINKED')
        c=client(a['account']);detail=await c.get(run_id)
        if detail['state']=='succeeded':
            artifacts=detail.get('artifacts',[])
            check(any(x['kind']=='result' for x in artifacts),'RESULT_REQUIRED')
            for artifact in artifacts:
                content=await c.artifact(run_id,artifact['id'])
                if artifact['kind']=='result':
                    try:detail['verified_result']=json.loads(content.decode('utf-8'))
                    except (ValueError,UnicodeError):raise RegistryError('RESULT_FORMAT_INVALID')
        with r.db:r.db.execute('UPDATE non1_requests SET observation=?,observed_at=? WHERE employee=? AND run_id=?',(encoded(detail),time.time(),id,run_id))
        return detail

    @router.get('/employees/{id}/runs/{run_id}')
    async def observed(id:str,run_id:str,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_employee(o,id)
            return await observe(r,o,id,run_id)

    @router.post('/employees/{id}/publish')
    async def publish(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_employee(o,id)
            a=o.eligible(id);row=r.get(id)
            check(row['version']==value.expected_version,'EMPLOYEE_VERSION_CONFLICT')
            trials=r.db.execute("SELECT run_id FROM non1_requests WHERE employee=? AND revision=? AND kind='trial' AND rowid>COALESCE((SELECT min_request_rowid FROM non1_activation_checks WHERE employee=?),0) ORDER BY rowid DESC",(id,row['draft'],id)).fetchall()
            check(trials and trials[0]['run_id'],'SUCCESSFUL_TRIAL_REQUIRED')
            detail=await observe(r,o,id,trials[0]['run_id'])
            check(detail['state']=='succeeded','SUCCESSFUL_TRIAL_REQUIRED')
            result=await r.publish(id,client(a['account']),expected_version=value.expected_version)
            with r.db:o.audit(who,'employee.published',id,dict(revision=result['active']))
            return result

    @router.post('/employees/{id}/submit')
    async def submit(id:str,value:Run,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_employee(o,id)
            a=o.eligible(id)
            result=await r.submit(id,value.work_type,value.sample,value.goal,value.key,client(a['account']))
            key='work:'+id+':'+value.key
            with r.db:
                r.db.execute('INSERT OR IGNORE INTO non1_requests(key,employee,revision,kind,request,run_id) VALUES (?,?,?,?,?,?)',
                    (key,id,result['revision'],'work',encoded(value.model_dump()),result['run_id']))
                o.audit(who,'work.submitted',id,dict(run_id=result['run_id']))
            return result

    @router.post('/employees/{id}/disable')
    async def disable(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_employee(o,id)
            o.assignment(id);identity=json.loads(r.get(id)['identity'])
            result=await r.disable(id,admin_factory(config['admin'],identity,r),expected_version=value.expected_version)
            with r.db:o.audit(who,'employee.disabled',id,dict(version=result['version']))
            return result
    from .authorization_api import install as install_authorization
    install_authorization(router,state,actor,config)
    from .templates import install as install_templates
    install_templates(router,state,actor,config)
    from .jobs import install as install_jobs
    install_jobs(router,state,actor,config)
    from .employee_lifecycle import install
    install(router, state, actor, client, admin_factory, config, employee)
    from .spaces import install as install_spaces
    install_spaces(router,state,actor,client)
    async def knowledge_reader(request:Request):
        caller=await actor(request)
        return Caller(str(caller),False,caller.session)
    from .knowledge import install as install_knowledge
    install_knowledge(router,state,actor,knowledge_reader,client)
    @asynccontextmanager
    async def semantic_state(who, work_id, value):
        try:
            async with governed_state(who, work_id, value) as context:
                yield context
        except PermissionError:
            raise AccessDenied('SEMANTIC_ACCESS_DENIED') from None
        except httpx.HTTPError:
            raise external_access.AccessUnavailable from None
        except (KeyError, TypeError, ValueError):
            raise HTTPException(409, 'SEMANTIC_VIEW_CHANGED') from None

    @asynccontextmanager
    async def governed_state(who, work_id, value):
        from .semantic_scope import identity_snapshot, work_participants
        if not getattr(semantic,'governed',lambda _:False)(work_id):
            async with state(who) as (r,o,a):
                yield r,o,a,None
            return
        if not oidc or not who.session:
            raise AccessDenied('OIDC_SESSION_REQUIRED')
        department, keys = semantic.people(work_id, str(who), value)
        async with registry_state(True) as (_,o,_auth):
            snapshot = identity_snapshot(o,operators,keys,department,external)
            if str(who) not in snapshot:
                raise AccessDenied('MEMBER_SCOPE_CHANGED')
        if external:
            verified = await work_participants(snapshot,operators,oidc.issuer,department,external)
        async with state(who) as (r,o,a):
            if (snapshot != identity_snapshot(o,operators,keys,department,external)
                    or not a.allows(department) or (external and str(who) not in verified)):
                raise AccessDenied('MEMBER_SCOPE_CHANGED')
            if not external:
                verified = await work_participants(snapshot,operators,oidc.issuer,department,None,o)
            host = semantic.governed_host(work_id,oidc.issuer,verified,snapshot)
            if value.get('kind')=='citation':
                a.business_actions = host.participant(str(who))[1]
            yield r,o,a,host

    @asynccontextmanager
    async def citation_state(who, work_id):
        async with semantic_state(who, work_id, {'kind':'citation'}) as (r,o,a,_host):
            yield r,o,a

    from .knowledge_citations import install as install_citations
    install_citations(router,state,actor,client,semantic=semantic, citation_state=citation_state)
    from .work_api import install as install_work
    install_work(router,state,actor,client)
    from .work_operations import install as install_operations
    install_operations(router,state,actor)
    from .intervention_api import install as install_interventions
    install_interventions(router,state,actor,client,config,approval_factory)
    if semantic is not None:
        from dios_sdk.tasks import ApiError
        from .semantic_scope import participants, resolve

        @router.post('/work-items/{work_id}/semantics')
        async def semantics(work_id:str, value:dict, who=Depends(knowledge_reader)):
            async with semantic_state(who,work_id,value) as (r,o,a,host):
                try:
                    if host:
                        dept = host.project.department
                        permit = host.permit(str(who),value)
                        scope = await resolve(r, o, a, work_id, client, dept, require_write=bool(permit) or value['kind']=='import',
                                              activating=bool(permit), permit=permit)
                        return await host.execute_governed(str(who),a,scope,value,client)
                    dept, writing = semantic.authorize(work_id, a, value)
                    if mode != 'local':
                        raise PermissionError
                    participant = participants(o, operators)
                    actor_id, _, _ = participant(str(who))
                    permit = None
                    if writing and not a.can_manage(dept):
                        if not hasattr(semantic, 'business_permit'):
                            raise PermissionError
                        permit = semantic.business_permit(work_id, a, value)
                        if not permit:
                            raise PermissionError
                        permit = dict(permit, actor=actor_id)
                    scope = await resolve(r, o, a, work_id, client, dept, require_write=writing,
                                          activating=value['kind']=='activateRelease', permit=permit)
                    scope['participant'] = participant
                    scope['task_participant'] = lambda key: participant(key, optional=True)
                    return await semantic.execute(actor_id, a, scope, value, client)
                except ApiError as exc:
                    if exc.status == 403:
                        raise AccessDenied('SEMANTIC_ACCESS_DENIED') from None
                    if exc.status in (404,409):
                        raise HTTPException(409,'SEMANTIC_SOURCE_UNAVAILABLE') from None
                    raise

    app.include_router(router,prefix="/api/v1")
    app.include_router(router,prefix="/api/non1",include_in_schema=False)
    return app


def main():
    import uvicorn
    parser=argparse.ArgumentParser(description='No.N1 independent organization and workforce API')
    parser.add_argument('--config',required=True);parser.add_argument('--port',type=int,default=13593)
    args=parser.parse_args()
    config=json.loads(load(args.config,private=True))
    uvicorn.run(create_app(config),host='127.0.0.1',port=args.port,access_log=False)

if __name__=='__main__':main()
