"""Knowledge bindings reuse space references and the public retrieval SDK."""
import time
import base64
import hashlib
import json
from uuid import uuid4
from fastapi import Depends
from pydantic import Field, field_validator
from urllib.parse import urlsplit
from dios_sdk import WorkloadError
from .spaces import Spaces
from .work_api import Strict
from .registry import check, digest, encoded
from . import document_lifecycle as documents

class Binding(Strict):
    name: str = Field(min_length=1,max_length=120)
    space_id: str = Field(min_length=1,max_length=200)
    link_id: str = Field(min_length=1,max_length=200)
    source_id: str = Field(max_length=160)
    expected_version: int = Field(default=0,ge=0)
    enabled: bool = True

class Upload(Strict):
    name: str = Field(min_length=1,max_length=120)
    space_id: str = Field(min_length=1,max_length=200)
    employee_id: str = Field(min_length=1,max_length=200)
    expected_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1,max_length=160)
    content_base64: str = Field(max_length=1398104)
    media_type: str = Field(default='application/octet-stream',max_length=160)
    document_id: str | None = None
    document_version: int | None = Field(default=None,ge=1)

class LibraryLink(Strict):
    space_id: str
    employee_id: str
    expected_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1,max_length=160)
    id: str
    revision: int = Field(ge=1)
    generation: str
    document_id: str | None = None
    document_version: int | None = None

class Lifecycle(Strict):
    expected_version: int = Field(ge=1)
    action: str = Field(pattern='^(archive|restore|delete)$')

class ExternalSource(Strict):
    expected_version: int = Field(ge=1)
    system: str = Field(min_length=1,max_length=120)
    record_id: str = Field(min_length=1,max_length=200)
    revision: str = Field(min_length=1,max_length=120)
    maintenance_url: str = Field(default='',max_length=2048)

    @field_validator('maintenance_url')
    @classmethod
    def safe_url(cls,value):
        if not value:return value
        parsed=urlsplit(value)
        if (value != value.strip() or any(ord(c)<33 for c in value) or '\\' in value
            or parsed.scheme not in ('http','https') or not parsed.hostname
            or parsed.username is not None or parsed.password is not None):
            raise ValueError('Use an HTTP(S) source page URL without credentials')
        return value

class Search(Strict):
    query: str = Field(min_length=1,max_length=1000)

class Knowledge:
    def __init__(self,r,o,a):
        self.r,self.o,self.a=r,o,a;self.spaces=Spaces(r,o,a)
        documents.schema(r)
        r.db.execute('CREATE TABLE IF NOT EXISTS non1_library_pins (link_id TEXT PRIMARY KEY,pin TEXT NOT NULL)')
        r.db.execute('CREATE TABLE IF NOT EXISTS non1_external_sources (document_id TEXT PRIMARY KEY,payload TEXT NOT NULL)')
        r.db.execute('CREATE TABLE IF NOT EXISTS non1_document_uploads (id TEXT PRIMARY KEY, digest TEXT NOT NULL, account TEXT NOT NULL, result TEXT)')
        r.db.execute('''CREATE TABLE IF NOT EXISTS non1_knowledge_bindings (
        id TEXT PRIMARY KEY,name TEXT NOT NULL,space_id TEXT NOT NULL,link_id TEXT NOT NULL,
        source_id TEXT NOT NULL,version INTEGER NOT NULL,enabled INTEGER NOT NULL,
        observed_at REAL,observation TEXT NOT NULL)''')
    def get(self,id):
        row=self.r.db.execute('SELECT * FROM non1_knowledge_bindings WHERE id=?',(id,)).fetchone()
        check(row is not None,'KNOWLEDGE_BINDING_NOT_FOUND')
        self.spaces.get(row['space_id'])
        with self.r.db:documents.remember(self.r,dict(row))
        external=self.r.db.execute('SELECT payload FROM non1_external_sources WHERE document_id=?',(id,)).fetchone()
        return dict(row,**documents.metadata(self.r,id),external=json.loads(external['payload']) if external else None)
    def reference(self,row,write=False,*,version_link=None):
        check(documents.metadata(self.r,row.get('id',''))['lifecycle']=='active','DOCUMENT_NOT_ACTIVE')
        space=self.spaces.get(row['space_id'])
        if write:
            from .access import AccessDenied
            if not self.a.can_manage(space['department_id']):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
        check(not space['archived'],'SPACE_ARCHIVED')
        link_id=version_link or row['link_id']
        if version_link:
            check(self.r.db.execute('SELECT 1 FROM non1_document_versions WHERE document_id=? AND link_id=?',(row['id'],version_link)).fetchone() is not None,'DOCUMENT_VERSION_NOT_FOUND')
        ref=next((x for x in self.spaces.links(row['space_id']) if x['id']==link_id and x['kind']=='object'),None)
        check(ref is not None,'SPACE_LINK_NOT_FOUND')
        self.spaces.validate_target(space,ref)
        assignment=self.spaces.employee(ref['employee_id'],space['department_id'])
        return ref,assignment['account']


def install(router,state,actor,reader,client):
    from . import knowledge_index
    knowledge_index.install(router,state,actor,client,Knowledge)

    async def library_request(who,space_id,employee_id,**body):
        from .published_library import request
        async with state(who) as (r,o,a):
            k=Knowledge(r,o,a)
            space=k.spaces.get(space_id)
            dep=space['department_id']
            check(a.can_manage(dep) and not space['archived'],'DEPARTMENT_ACCESS_DENIED')
            k.spaces.employee(employee_id,dep)
        return await request(employee_id,dep,**body)

    @router.get('/knowledge/library/items')
    async def library_list(space_id:str,employee_id:str,who=Depends(actor)):
        return await library_request(who,space_id,employee_id,op='list')

    @router.post('/knowledge/library/link')
    async def link_library(value:LibraryLink,who=Depends(actor)):
        pin=value.model_dump(include={'id','revision','generation'})
        data=await library_request(who,value.space_id,value.employee_id,op='read',**pin)
        raw=data['text'].encode()
        check(len(data['name'])<=120 and hashlib.sha256(raw).hexdigest()==data['digest'],'LIBRARY_VIEW_CHANGED')
        upload_value=Upload(**value.model_dump(exclude=set(pin)),name=data['name'],
            content_base64=base64.b64encode(raw).decode(),media_type='text/plain')
        return await save_upload(upload_value,who,pin)

    @router.post('/knowledge/uploads')
    async def upload(value:Upload,who=Depends(actor)):
        return await save_upload(value,who,None)

    async def save_upload(value,who,pin):
        try:data=base64.b64decode(value.content_base64,validate=True)
        except ValueError:check(False,'INVALID_FILE_ENCODING')
        check(len(data)<=1048576,'INVALID_FILE_SIZE')
        upload_id='upload-'+digest([who,value.idempotency_key])
        payload=value.model_dump(exclude={'content_base64'},exclude_none=True);payload['sha256']=hashlib.sha256(data).hexdigest()
        if pin:payload['library']=pin
        hashed=digest(payload);previous=None
        async with state(who) as (r,o,a):
            k=Knowledge(r,o,a);space=k.spaces.get(value.space_id)
            from .access import AccessDenied
            if not a.can_manage(space['department_id']):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
            check(not space['archived'],'SPACE_ARCHIVED')
            assignment=k.spaces.employee(value.employee_id,space['department_id']);account=assignment['account']
            old=r.db.execute('SELECT * FROM non1_document_uploads WHERE id=?',(upload_id,)).fetchone()
            if old:
                check(old['digest']==hashed and old['account']==account,'UPLOAD_CONFLICT')
                if old['result']:return k.get(json.loads(old['result'])['id'])
            documents.require_unpaused(r,upload_id)
            if value.document_id:
                document=k.get(value.document_id)
                linked=r.db.execute('SELECT pin FROM non1_library_pins WHERE link_id=?',(document['link_id'],)).fetchone()
                check((not linked and not pin) or (linked and pin and json.loads(linked['pin'])['id']==pin['id']
                      and json.loads(linked['pin'])['revision']<pin['revision']),'LIBRARY_VIEW_CHANGED')
                check(document['owned'] and document['space_id']==value.space_id,'DOCUMENT_SOURCE_OWNED_ELSEWHERE')
                check(document['lifecycle']=='active','DOCUMENT_NOT_ACTIVE')
                if not old:check(document['version']==value.document_version,'KNOWLEDGE_VERSION_CONFLICT')
                previous,_=k.reference(document,True)
                check(previous['employee_id']==value.employee_id,'UPLOAD_ACCOUNT_CHANGED')
            elif not old:check(space['version']==value.expected_version,'SPACE_VERSION_CONFLICT')
            if not old:
                with r.db:r.db.execute('INSERT INTO non1_document_uploads VALUES (?,?,?,NULL)',(upload_id,hashed,account))
        options=dict(object_id=previous['target_id'],expected_version=previous['object_version']) if previous else {}
        result=await client(account).publish_file(data,idempotency_key=upload_id,media_type=value.media_type,**options)
        ref=result.get('ref',{});descriptor=result.get('descriptor',{})
        check(ref.get('kind')=='file' and ref.get('version')==(previous['object_version']+1 if previous else 1) and isinstance(ref.get('id'),str),'UPLOAD_RESULT_INVALID')
        if previous:check(ref['id']==previous['target_id'],'UPLOAD_RESULT_INVALID')
        check(descriptor.get('digest')=='sha256:'+payload['sha256'] and descriptor.get('size')==len(data),'UPLOAD_RESULT_INVALID')
        receipt=dict(object_ref={k:ref[k] for k in ('kind','id','version')},sha256=payload['sha256'],size=len(data),
            actor=who,space_id=value.space_id,employee_id=value.employee_id,document_id=value.document_id)
        async with documents.unregistered_on_denial(r.root,upload_id,receipt),state(who) as (r,o,a):
            k=Knowledge(r,o,a);space=k.spaces.get(value.space_id)
            from .access import AccessDenied
            if not a.can_manage(space['department_id']):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
            check(not space['archived'],'SPACE_ARCHIVED')
            check(k.spaces.employee(value.employee_id,space['department_id'])['account']==account,'UPLOAD_ACCOUNT_CHANGED')
            old=r.db.execute('SELECT * FROM non1_document_uploads WHERE id=?',(upload_id,)).fetchone()
            if old['result']:return k.get(json.loads(old['result'])['id'])
            documents.require_unpaused(r,upload_id,receipt['object_ref'])
            if previous:
                document=k.get(value.document_id);check(document['version']==value.document_version,'KNOWLEDGE_VERSION_CONFLICT')
                now_ref,_=k.reference(document,True)
                check(now_ref==previous and document['lifecycle']=='active','KNOWLEDGE_VERSION_CONFLICT')
            kid=value.document_id or 'knowledge-'+uuid4().hex;lid='link-'+uuid4().hex
            link=dict(kind='object',target_id=ref['id'],title=value.name,employee_id=value.employee_id,
                object_kind='file',object_version=ref['version'],purpose='reference')
            with r.db:
                r.db.execute('INSERT INTO non1_space_links VALUES (?,?,?,?)',(lid,value.space_id,encoded(link),time.time()))
                if previous:
                    r.db.execute("UPDATE non1_knowledge_bindings SET name=?,link_id=?,source_id='',version=version+1,observed_at=NULL,observation='uploaded' WHERE id=?",(value.name,lid,kid))
                else:r.db.execute('INSERT INTO non1_knowledge_bindings VALUES (?,?,?,?,?,1,1,NULL,?)',(kid,value.name,value.space_id,lid,'','uploaded'))
                if pin:
                    r.db.execute('INSERT INTO non1_library_pins VALUES (?,?)',(lid,encoded(pin)))
                    r.db.execute('UPDATE non1_knowledge_bindings SET source_id=? WHERE id=?',('library:'+pin['id'],kid))
                documents.remember(r,dict(id=kid,name=value.name,link_id=lid),who,owned=True)
                r.db.execute('UPDATE non1_document_uploads SET result=? WHERE id=?',(encoded({'id':kid}),upload_id))
                k.spaces.bump(value.space_id,who,'uploaded',dict(knowledge_id=kid,object_ref=ref,sha256=payload['sha256']))
            return k.get(kid)

    @router.get('/knowledge')
    async def listing(who=Depends(actor)):
        async with state(who) as (r,o,a):
            k=Knowledge(r,o,a);items=[]
            for row in r.db.execute('SELECT k.* FROM non1_knowledge_bindings k JOIN non1_spaces s ON s.id=k.space_id ORDER BY k.name'):
                space=r.db.execute('SELECT * FROM non1_spaces WHERE id=?',(row['space_id'],)).fetchone()
                if a.allows(space['department_id']):
                    item=k.get(row['id']);manage=a.can_manage(space['department_id'])
                    if item['lifecycle']=='active' or manage:items.append(dict(item,can_manage=manage,space_name=space['name']))
            return dict(items=items)

    async def save(value,who,id=None):
        async with state(who) as (r,o,a):
            k=Knowledge(r,o,a)
            if id:
                old=k.get(id)
                check(old['version']==value.expected_version,'KNOWLEDGE_VERSION_CONFLICT')
                check(old['space_id']==value.space_id,'KNOWLEDGE_SPACE_IMMUTABLE')
                check(old['lifecycle']=='active','DOCUMENT_NOT_ACTIVE')
                if old['owned']:check(old['link_id']==value.link_id,'DOCUMENT_VERSION_IMMUTABLE')
            else:
                check(value.expected_version==0,'KNOWLEDGE_VERSION_CONFLICT')
                check(bool(value.source_id),'KNOWLEDGE_SOURCE_REQUIRED')
            if value.source_id.startswith('library:') or (id and old['source_id'].startswith('library:')):
                check(id and value.source_id==old['source_id'],'LIBRARY_VIEW_CHANGED')
            space=k.spaces.get(value.space_id)
            from .access import AccessDenied
            if not a.can_manage(space['department_id']):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
            if value.enabled:k.reference(value.model_dump(),True)
            id=id or 'knowledge-'+uuid4().hex
            with r.db:
                r.db.execute('INSERT INTO non1_knowledge_bindings VALUES (?,?,?,?,?,?,?,NULL,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,link_id=excluded.link_id,source_id=excluded.source_id,version=excluded.version,enabled=excluded.enabled,observed_at=NULL,observation=excluded.observation',
                    (id,value.name,value.space_id,value.link_id,value.source_id,value.expected_version+1,value.enabled,'not_observed'))
                o.audit(who,'knowledge.configured',id,value.model_dump())
            return k.get(id)

    @router.post('/knowledge')
    async def create(value:Binding,who=Depends(actor)):return await save(value,who)
    @router.put('/knowledge/{id}')
    async def update(id:str,value:Binding,who=Depends(actor)):return await save(value,who,id)

    @router.put('/knowledge/{id}/external-source')
    async def external_source(id:str,value:ExternalSource,who=Depends(actor)):
        async with state(who) as (r,o,a):
            k=Knowledge(r,o,a);row=k.get(id);space=k.spaces.get(row['space_id'])
            from .access import AccessDenied
            if not a.can_manage(space['department_id']):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
            check(not row['owned'],'DOCUMENT_SOURCE_IS_LOCAL')
            check(row['lifecycle']=='active' and not space['archived'],'DOCUMENT_NOT_ACTIVE')
            check(row['version']==value.expected_version,'KNOWLEDGE_VERSION_CONFLICT')
            payload=value.model_dump(exclude={'expected_version'})
            with r.db:
                r.db.execute('INSERT OR REPLACE INTO non1_external_sources VALUES (?,?)',(id,encoded(payload)))
                r.db.execute('UPDATE non1_knowledge_bindings SET version=version+1 WHERE id=?',(id,))
                k.spaces.bump(row['space_id'],who,'document.external_source',dict(document_id=id,**payload))
            return k.get(id)

    @router.get('/knowledge/{id}/versions')
    async def versions(id:str,who=Depends(reader)):
        async with state(who) as (r,o,a):
            k=Knowledge(r,o,a);row=k.get(id)
            if row['lifecycle']!='active' and not a.can_manage(k.spaces.get(row['space_id'])['department_id']):
                from .access import AccessDenied
                raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
            return dict(items=[dict(x) for x in r.db.execute('SELECT * FROM non1_document_versions WHERE document_id=? ORDER BY number DESC',(id,))])

    @router.post('/knowledge/{id}/lifecycle')
    async def lifecycle(id:str,value:Lifecycle,who=Depends(actor)):
        async with state(who) as (r,o,a):
            k=Knowledge(r,o,a);row=k.get(id);space=k.spaces.get(row['space_id'])
            from .access import AccessDenied
            if not a.can_manage(space['department_id']):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
            check(row['version']==value.expected_version,'KNOWLEDGE_VERSION_CONFLICT')
            prior=r.db.execute('SELECT * FROM non1_document_state WHERE id=?',(id,)).fetchone()
            current=prior['state']
            if value.action=='archive':
                check(current=='active','INVALID_DOCUMENT_TRANSITION');target='archived'
            elif value.action=='delete':
                check(current!='deleted','INVALID_DOCUMENT_TRANSITION');target='deleted'
            else:
                check(current!='active','INVALID_DOCUMENT_TRANSITION')
                target=prior['previous_state'] if current=='deleted' else 'active'
            with r.db:
                r.db.execute('UPDATE non1_document_state SET state=?,previous_state=? WHERE id=?',(target,current if value.action=='delete' else 'active',id))
                r.db.execute('UPDATE non1_knowledge_bindings SET version=version+1,observed_at=NULL WHERE id=?',(id,))
                k.spaces.bump(row['space_id'],who,'document.'+value.action,dict(document_id=id,state=target))
            return k.get(id)

    @router.post('/knowledge/{id}/search')
    async def search(id:str,value:Search,who=Depends(reader)):
        async with state(who) as (r,o,a):
            k=Knowledge(r,o,a);row=k.get(id);check(row['enabled'],'KNOWLEDGE_BINDING_DISABLED');check(bool(row['source_id']),'KNOWLEDGE_NOT_INDEXED');ref,account=k.reference(row)
            check(not row['source_id'].startswith('library:'),'WORK_AUTHORIZATION_REQUIRED')
            managed=row['owned'] and knowledge_index.latest(r,row['link_id']) is not None
        c=client(account)
        try:
            capabilities=await c.knowledge_capabilities()
            if managed:
                check('index.status' in capabilities['operations'],'KNOWLEDGE_NOT_INDEXED')
                requested=dict(kind=ref['object_kind'],id=ref['target_id'],version=ref['object_version'])
                target=await c.knowledge_index_target(requested)
                async with state(who) as (r,o,a):
                    check(target['target']['object_ref']==requested and target['target']['source_id']==row['source_id'] and
                          knowledge_index.published(r,row['link_id'],account,target),'KNOWLEDGE_NOT_INDEXED')
            if managed and 'search.scoped' in capabilities['operations']:
                # The employee tool performs the actual read inside its authorized run.
                return dict(state='employee_only',items=[],observed_at=time.time(),provider=capabilities.get('provider'))
            result=await c.search_knowledge(value.query,limit=20)
            if managed:
                check(target==await c.knowledge_index_target(requested),'KNOWLEDGE_VIEW_CHANGED')
            check(result.get('contract')=='dios.knowledge/v1' and isinstance(result.get('items'),list),'KNOWLEDGE_CONTRACT_INVALID')
            expected=dict(kind=ref['object_kind'],id=ref['target_id'],version=ref['object_version'])
            items=[x for x in result['items'] if x.get('source_id')==row['source_id'] and x.get('object_ref')==expected]
            await c.object_version(ref['object_kind'],ref['target_id'],ref['object_version'])
            observation='matched' if items else 'no_match_in_provider_results'
            payload=dict(items=items,provider=result.get('provider'),capabilities=capabilities,provider_limit=20)
        except (WorkloadError,TimeoutError,OSError) as exc:
            observation='unavailable';payload=dict(items=[],reason=getattr(exc,'code','SERVICE_UNAVAILABLE'))
        # Re-resolve application identity, grants and binding after the remote read.
        async with state(who) as (r,o,a):
            k=Knowledge(r,o,a);current=k.get(id);check(current['enabled'] and current['version']==row['version'],'KNOWLEDGE_VIEW_CHANGED')
            now_ref,now_account=k.reference(current);check(now_ref==ref and now_account==account,'KNOWLEDGE_VIEW_CHANGED')
            now=time.time()
            with r.db:r.db.execute('UPDATE non1_knowledge_bindings SET observed_at=?,observation=? WHERE id=?',(now,observation,id))
            return dict(state=observation,observed_at=now,**payload)