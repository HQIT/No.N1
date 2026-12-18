"""Application spaces and references; content remains behind the public DiOS SDK."""
import json
import time
from uuid import uuid4
from typing import Literal
from fastapi import Depends, Query
from fastapi.responses import Response
from pydantic import Field
from dios_sdk import WorkloadError
from .work_api import Strict, Board
from .registry import check, encoded, RegistryError
from .access import AccessDenied

class SpaceInput(Strict):
    name: str = Field(min_length=1,max_length=120)
    description: str = Field(default='',max_length=2000)
    department_id: str = Field(min_length=1,max_length=200)
    expected_version: int = Field(default=0,ge=0)
    archived: bool = False

class LinkInput(Strict):
    expected_version: int = Field(ge=1)
    kind: Literal['employee','work','object']
    target_id: str = Field(min_length=1,max_length=200)
    title: str = Field(default='',max_length=200)
    employee_id: str | None = None
    object_kind: str | None = Field(default=None,max_length=100,pattern=r'^[a-z][a-z0-9_-]*$')
    object_version: int | None = Field(default=None,ge=1)
    purpose: Literal['input','reference','result'] = 'reference'

class Version(Strict):
    expected_version: int = Field(ge=1)

class Spaces:
    def __init__(self,r,o,access):
        self.r,self.o,self.access=r,o,access
        r.db.executescript('''CREATE TABLE IF NOT EXISTS non1_spaces (
        id TEXT PRIMARY KEY,name TEXT NOT NULL,description TEXT NOT NULL,department_id TEXT NOT NULL,
        version INTEGER NOT NULL,archived INTEGER NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS non1_space_links (
        id TEXT PRIMARY KEY,space_id TEXT NOT NULL,payload TEXT NOT NULL,created_at REAL NOT NULL,
        UNIQUE(space_id,payload));''')

    def get(self,id,write=False,version=None):
        row=self.r.db.execute('SELECT * FROM non1_spaces WHERE id=?',(id,)).fetchone()
        check(row is not None,'SPACE_NOT_FOUND')
        self.access.require_department(row['department_id'])
        if write:
            if not self.access.can_manage(row['department_id']):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
            check(row['version']==version,'SPACE_VERSION_CONFLICT')
        return dict(row)

    def employee(self,id,department):
        self.access.require_employee(self.o,id)
        a=self.o.assignment(id)
        check(a['department_id']==department,'SPACE_DEPARTMENT_MISMATCH')
        self.o.active('departments',department)
        return a

    def validate_target(self,space,value):
        if value['kind']=='employee':self.employee(value['target_id'],space['department_id'])
        elif value['kind']=='work':
            b=Board(self.r,self.o,self.access);row=b.get(value['target_id']);meta=b.metadata(row['id'])
            check(meta and meta['department_id']==space['department_id'],'SPACE_DEPARTMENT_MISMATCH')
        else:
            check(value['employee_id'] and value['object_kind'] and value['object_version'],'OBJECT_REFERENCE_REQUIRED')
            self.employee(value['employee_id'],space['department_id'])
            from .document_lifecycle import require_active
            require_active(self.r,value)

    def links(self,id):
        return [dict(id=x['id'],**json.loads(x['payload'])) for x in self.r.db.execute('SELECT * FROM non1_space_links WHERE space_id=? ORDER BY created_at',(id,))]

    def detail(self,id):
        row=self.get(id)
        links=[]
        for value in self.links(id):
            try:self.validate_target(row,value);links.append(dict(value,available=True))
            except (AccessDenied,RegistryError):
                # Historical association retained, restricted metadata not disclosed.
                links.append(dict(id=value['id'],kind=value['kind'],available=False))
        return dict(**row,can_manage=self.access.can_manage(row['department_id']),links=links)

    def bump(self,id,who,action,details):
        self.r.db.execute('UPDATE non1_spaces SET version=version+1,updated_at=? WHERE id=?',(time.time(),id))
        self.o.audit(who,'space.'+action,id,details)


def install(router,state,actor,client):
    @router.get('/spaces')
    async def listing(q:str=Query('',max_length=200),archived:bool=False,work_id:str='',who=Depends(actor)):
        async with state(who) as (r,o,a):
            s=Spaces(r,o,a);items=[]
            if work_id:Board(r,o,a).get(work_id)
            for row in r.db.execute('SELECT * FROM non1_spaces ORDER BY updated_at DESC'):
                if not a.allows(row['department_id']) or bool(row['archived'])!=archived:continue
                if q.casefold() not in row['name'].casefold():continue
                if work_id and not any(x['kind']=='work' and x['target_id']==work_id for x in s.links(row['id'])):continue
                items.append(dict(row,can_manage=a.can_manage(row['department_id'])))
            return dict(items=items)

    @router.post('/spaces')
    async def create(value:SpaceInput,who=Depends(actor)):
        async with state(who) as (r,o,a):
            s=Spaces(r,o,a);a.require_department(value.department_id);o.active('departments',value.department_id)
            check(value.expected_version==0 and not value.archived,'INVALID_NEW_SPACE')
            id='space-'+uuid4().hex;now=time.time()
            with r.db:
                r.db.execute('INSERT INTO non1_spaces VALUES (?,?,?,?,1,0,?,?)',(id,value.name,value.description,value.department_id,now,now))
                o.audit(who,'space.created',id,value.model_dump())
            return s.detail(id)

    @router.get('/spaces/{id}')
    async def detail(id:str,who=Depends(actor)):
        async with state(who) as (r,o,a):return Spaces(r,o,a).detail(id)

    @router.put('/spaces/{id}')
    async def update(id:str,value:SpaceInput,who=Depends(actor)):
        async with state(who) as (r,o,a):
            s=Spaces(r,o,a);old=s.get(id,True,value.expected_version)
            check(old['department_id']==value.department_id,'SPACE_DEPARTMENT_IMMUTABLE')
            with r.db:
                r.db.execute('UPDATE non1_spaces SET name=?,description=?,archived=? WHERE id=?',(value.name,value.description,value.archived,id))
                s.bump(id,who,'updated',value.model_dump())
            return s.detail(id)

    @router.post('/spaces/{id}/links')
    async def link(id:str,value:LinkInput,who=Depends(actor)):
        async with state(who) as (r,o,a):
            s=Spaces(r,o,a);space=s.get(id,True,value.expected_version);check(not space['archived'],'SPACE_ARCHIVED')
            payload=value.model_dump(exclude={'expected_version'});s.validate_target(space,payload)
            if value.kind=='object':
                c=client(s.employee(value.employee_id,space['department_id'])['account'])
                await c.object_version(value.object_kind,value.target_id,value.object_version)
            with r.db:
                existing=next((x for x in s.links(id) if all(x[k]==v for k,v in payload.items())),None)
                if not existing:
                    r.db.execute('INSERT INTO non1_space_links VALUES (?,?,?,?)',('link-'+uuid4().hex,id,encoded(payload),time.time()))
                    s.bump(id,who,'linked',payload)
            return s.detail(id)

    @router.post('/spaces/{id}/links/{link_id}/remove')
    async def remove(id:str,link_id:str,value:Version,who=Depends(actor)):
        async with state(who) as (r,o,a):
            s=Spaces(r,o,a);space=s.get(id,True,value.expected_version);check(not space['archived'],'SPACE_ARCHIVED')
            check(any(x['id']==link_id for x in s.links(id)),'SPACE_LINK_NOT_FOUND')
            if r.db.execute("SELECT 1 FROM sqlite_master WHERE name='non1_document_versions'").fetchone():
                managed=r.db.execute('SELECT 1 FROM non1_document_versions v JOIN non1_document_state d ON d.id=v.document_id WHERE v.link_id=? AND d.owned=1',(link_id,)).fetchone()
                check(not managed,'DOCUMENT_MANAGED_IN_LIBRARY')
            with r.db:
                r.db.execute('DELETE FROM non1_space_links WHERE id=? AND space_id=?',(link_id,id));s.bump(id,who,'unlinked',dict(link_id=link_id))
            return s.detail(id)

    async def reference(id,link_id,who,download):
        async with state(who) as (r,o,a):
            s=Spaces(r,o,a);space=s.get(id)
            ref=next((x for x in s.links(id) if x['id']==link_id and x['kind']=='object'),None)
            check(ref is not None,'SPACE_LINK_NOT_FOUND');s.validate_target(space,ref)
            c=client(s.employee(ref['employee_id'],space['department_id'])['account'])
            try:
                if download:
                    blob=await c.download_object(ref['object_kind'],ref['target_id'],ref['object_version'])
                    return Response(blob,media_type='application/octet-stream',headers={'Content-Disposition':'attachment; filename="document.bin"','Cache-Control':'no-store'})
                return dict(state='available',observed_at=time.time(),object=await c.object_version(ref['object_kind'],ref['target_id'],ref['object_version']))
            except WorkloadError as exc:
                if download:raise
                return dict(state='unavailable',reason=exc.code,observed_at=time.time())

    @router.get('/spaces/{id}/links/{link_id}/object')
    async def observe(id:str,link_id:str,who=Depends(actor)):return await reference(id,link_id,who,False)
    @router.get('/spaces/{id}/links/{link_id}/download')
    async def download(id:str,link_id:str,who=Depends(actor)):return await reference(id,link_id,who,True)
