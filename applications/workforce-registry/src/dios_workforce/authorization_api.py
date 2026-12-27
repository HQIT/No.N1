"""Explicit organization role mappings using existing identity subjects."""
from fastapi import Depends
from pydantic import Field
from typing import Literal
from .service import Strict
from .registry import check
from .authorization import Authorization
from .access import AccessDenied
from .jobs import Jobs

class Group(Strict):
    name:str=Field(min_length=1,max_length=120)
    member_ids:list[str]=Field(default_factory=list,max_length=500)
    active:bool=True
    expected_version:int=Field(default=0,ge=0)
class Grant(Strict):
    role:Literal['organization_admin','department_admin','reader']
    department_ids:list[str]=Field(default_factory=list,max_length=500)
class Grants(Strict):
    grants:list[Grant]=Field(max_length=30)
    expected_version:int=Field(ge=0)
class Binding(Strict):
    member_id:str|None=None
    expected_version:int=Field(ge=0)
class MembershipJob(Strict):
    department_id:str
    job_id:str|None=None
class MemberJobs(Strict):
    assignments:list[MembershipJob]=Field(max_length=100)
    expected_version:int=Field(ge=1)

def install(router,state,actor,config):
    external=config.get('authorization_mode')=='external'
    async def local_actor(who=Depends(actor)):
        if external:raise AccessDenied('EXTERNAL_AUTHORIZATION')
        return who

    @router.get('/authorization')
    async def view(who=Depends(local_actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy();return Authorization(o).view(config)

    @router.post('/authorization/groups')
    async def group(value:Group,who=Depends(local_actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy();return Authorization(o).save_group(value.model_dump(),who)

    @router.put('/authorization/groups/{id}')
    async def group_update(id:str,value:Group,who=Depends(local_actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy();return Authorization(o).save_group(value.model_dump(),who,id)

    @router.put('/authorization/groups/{id}/grants')
    async def grants(id:str,value:Grants,who=Depends(local_actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy();return Authorization(o).grant(id,value.model_dump(),who)

    @router.put('/authorization/operators/{id}/member')
    async def binding(id:str,value:Binding,who=Depends(local_actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy();return Authorization(o).bind(id,value.model_dump(),who,config)

    @router.put('/members/{id}/jobs')
    async def jobs(id:str,value:MemberJobs,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_member_write(o,id);member=o.active('members',id)
            check(member['version']==value.expected_version,'ORGANIZATION_VERSION_CONFLICT')
            existing={m['department_id']:m.get('job_id') for m in member['memberships']}
            check(len({a.department_id for a in value.assignments})==len(value.assignments),'INVALID_MEMBERSHIPS')
            for a in value.assignments:
                check(a.department_id in existing,'MEMBERSHIP_REQUIRED');Jobs(o).check(a.job_id,existing[a.department_id])
            with o.db:
                for a in value.assignments:o.db.execute('INSERT OR REPLACE INTO non1_membership_jobs VALUES (?,?,?)',(id,a.department_id,a.job_id))
                o.db.execute('UPDATE non1_members SET version=version+1 WHERE id=?',(id,))
                o.audit(who,'member.jobs.saved',id,value.model_dump())
            return o.get('members',id)
