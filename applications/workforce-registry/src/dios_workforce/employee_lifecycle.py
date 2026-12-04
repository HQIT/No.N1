"""Employee lifecycle; independent identities and per-item bulk outcomes."""
import hashlib
import json
from fastapi import Depends
from pydantic import Field
from dios_sdk import WorkloadError
from .registry import RegistryError, check, encoded, validate
from .service import Strict, Employee, Version

class EditEmployee(Strict):
    job_id: str|None=None
    name: str=Field(min_length=1,max_length=120)
    role: str=Field(min_length=1,max_length=200)
    responsibilities: str=Field(min_length=1,max_length=2000)
    expected_version: int=Field(ge=1)

class Batch(Strict):
    job_id: str|None=None
    template_version: str|None=None
    key: str=Field(min_length=1,max_length=100,pattern=r'^[a-zA-Z0-9._-]+$')
    name: str=Field(min_length=1,max_length=100)
    department_id: str
    template: str
    accounts: list[str]=Field(min_length=1,max_length=20)


def install(router,state,actor,client,admin_factory,config,create):
    from .jobs import Jobs
    def draft_access(o,access,id):
        d=o.employee_draft(id);check(d is not None,'EMPLOYEE_NOT_FOUND')
        if d['department_id'] is None:access.require_hierarchy()
        else:access.require_department(d['department_id'])
        return d

    @router.put('/employees/{id}')
    async def edit(id:str,value:EditEmployee,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_employee(o,id);o.assignment(id)
            row=r.get(id);check(row['state'] not in ('deleted','enabling','disabling'),'EMPLOYEE_NOT_EDITABLE')
            source=r.db.execute('SELECT template FROM revisions WHERE employee=? AND revision=?',(id,row['draft'])).fetchone()
            template=json.loads(source[0])
            original=r.revision(id,row['draft'])
            job_id=value.job_id if 'job_id' in value.model_fields_set else original.get('job_id')
            Jobs(o).check(job_id,original.get('job_id'))
            overrides=dict(original,**value.model_dump(exclude={'expected_version','job_id'}),job_id=job_id)
            result=r.revise(id,template['id'],template['version'],overrides,expected_version=value.expected_version)
            with r.db:o.audit(who,'employee.edited',id,dict(revision=result['draft']))
            return result

    @router.delete('/employee-drafts/{id}')
    async def delete_draft(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            d=draft_access(o,access,id)
            check(not r.db.execute('SELECT 1 FROM employees WHERE id=?',(id,)).fetchone(),'EMPLOYEE_ALREADY_BOUND')
            check(d['version']==value.expected_version,'EMPLOYEE_VERSION_CONFLICT')
            check(not d['deleted_at'],'EMPLOYEE_DELETED')
            with r.db:
                r.db.execute('UPDATE non1_employee_drafts SET deleted_at=CURRENT_TIMESTAMP,version=version+1 WHERE employee=?',(id,))
                o.audit(who,'employee.deleted',id,{})
            return o.employee_draft(id)

    @router.post('/employee-drafts/{id}/restore')
    async def restore_draft(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            d=draft_access(o,access,id)
            check(d['version']==value.expected_version,'EMPLOYEE_VERSION_CONFLICT');check(d['deleted_at'],'EMPLOYEE_NOT_DELETED')
            with r.db:
                r.db.execute('UPDATE non1_employee_drafts SET deleted_at=NULL,version=version+1 WHERE employee=?',(id,))
                o.audit(who,'employee.restored',id,{})
            return o.employee_draft(id)

    @router.delete('/employees/{id}')
    async def delete(id:str,value:Version,who=Depends(actor)):
        # Revocation must finish before archival. History and identity reservation survive.
        async with state(who) as (r,o,access):
            access.require_employee(o,id);o.assignment(id);row=r.get(id)
            check(row['version']==value.expected_version,'EMPLOYEE_VERSION_CONFLICT')
            check(row['state']=='disabled','DISABLE_BEFORE_DELETE')
            with r.db:
                r.db.execute("UPDATE employees SET state='deleted',version=version+1 WHERE id=?",(id,))
                o.audit(who,'employee.deleted',id,{})
            return r.get(id)

    @router.post('/employees/{id}/restore')
    async def restore(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_employee(o,id);o.assignment(id);row=r.get(id)
            check(row['version']==value.expected_version,'EMPLOYEE_VERSION_CONFLICT');check(row['state']=='deleted','EMPLOYEE_NOT_DELETED')
            with r.db:
                r.db.execute("UPDATE employees SET state='disabled',version=version+1 WHERE id=?",(id,))
                o.audit(who,'employee.restored',id,{})
            return r.get(id)

    @router.post('/employees/{id}/enable')
    async def enable(id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,access):
            access.require_employee(o,id);a=o.eligible(id);access.require_account(a['account'],config['accounts'])
            row=r.get(id);check(row['version']==value.expected_version,'EMPLOYEE_VERSION_CONFLICT')
            check(row['state'] in ('disabled','enabling'),'EMPLOYEE_NOT_DISABLED')
            identity=json.loads(row['identity']);admin=admin_factory(config['admin'],identity['scope'],r)
            if row['state']=='disabled':
                current=await admin.projection(identity['id'])
                check(current['issuer']==identity['issuer'] and current['scope']==identity['scope'],'EMPLOYEE_IDENTITY_MISMATCH')
                # Do not recreate grants, tokens, expiry or permissions. Only explicitly re-enable.
                intent=dict(principal_id=identity['id'],expected_revision=current['revision'],changes={'enabled':True})
                with r.db:
                    r.db.execute("UPDATE employees SET state='enabling',disable_intent=? WHERE id=?",(encoded(intent),id))
                    o.audit(who,'employee.enable-requested',id,intent)
            else:intent=json.loads(row['disable_intent'])
            receipt=await admin.apply(intent)
            check(receipt.get('principal_id')==identity['id'] and receipt.get('enabled') is True and receipt.get('revision')==intent['expected_revision']+1,'INVALID_ENABLE_RECEIPT')
            try:
                await validate(r.revision(id,row['draft']),client(a['account']),identity)
            except (RegistryError,WorkloadError,OSError,TimeoutError):
                # Failed validation leaves no enabled execution credential behind.
                await r.disable(id,admin,expected_version=row['version'])
                raise
            with r.db:
                r.db.execute("UPDATE employees SET state='draft',active=NULL,version=version+1,disable_intent=NULL WHERE id=?",(id,))
                r.db.execute('INSERT OR REPLACE INTO non1_activation_checks VALUES (?,(SELECT COALESCE(MAX(rowid),0) FROM non1_requests))',(id,))
                o.audit(who,'employee.enabled-for-validation',id,receipt)
            return r.get(id)

    @router.post('/employee-batches')
    async def batch(value:Batch,who=Depends(actor)):
        check(len(value.accounts)==len(set(value.accounts)),'DUPLICATE_EXECUTION_IDENTITY')
        # Pin the batch definition before creating any employee; retries retain identities.
        async with state(who) as (r,o,access):
            access.require_department(value.department_id);o.active('departments',value.department_id)
            for account in value.accounts:access.require_account(account,config['accounts'])
            template=Jobs(o).template(value.template,config['templates'])
            digest=hashlib.sha256(encoded(template).encode()).hexdigest()
            check(value.template_version is None or value.template_version==digest,'TEMPLATE_VERSION_CONFLICT')
            job_id=value.job_id if 'job_id' in value.model_fields_set else template.get('job_id')
            Jobs(o).check(job_id)
            check(not template.get('job_id') or template['job_id']==job_id,'TEMPLATE_JOB_MISMATCH')
            value=value.model_copy(update={'template_version':digest,'job_id':job_id})
            r.db.execute('CREATE TABLE IF NOT EXISTS non1_employee_batches (key TEXT PRIMARY KEY,request TEXT NOT NULL)')
            request=encoded(value.model_dump());old=r.db.execute('SELECT request FROM non1_employee_batches WHERE key=?',(value.key,)).fetchone()
            check(not old or old[0]==request,'IDEMPOTENCY_CONFLICT')
            with r.db:r.db.execute('INSERT OR IGNORE INTO non1_employee_batches VALUES (?,?)',(value.key,request))
        outcomes=[]
        for n,account in enumerate(value.accounts,1):
            key='batch-'+hashlib.sha256(encoded([value.key,n]).encode()).hexdigest()
            try:
                result=await create(Employee(key=key,name=f'{value.name} {n:02}',department_id=value.department_id,template=value.template,template_version=value.template_version,job_id=value.job_id,account=account),who)
                outcomes.append(dict(index=n,employee_id=result['id'],state=result['state'],ok=True))
            except (RegistryError,WorkloadError,OSError,TimeoutError) as exc:
                outcomes.append(dict(index=n,ok=False,error=str(exc) if isinstance(exc,RegistryError) else getattr(exc,'code','SERVICE_UNAVAILABLE')))
        return dict(key=value.key,items=outcomes)
