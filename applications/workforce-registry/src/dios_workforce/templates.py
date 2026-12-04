"""Versioned No.N1 template configuration; execution authority remains in DiOS."""
import json
import time
from fastapi import Depends
from packaging.specifiers import InvalidSpecifier
from pydantic import Field
from .registry import check, definition, digest, encoded
from .service import Strict

class TemplateWrite(Strict):
    definition: dict
    expected_version: str|None=None

class TemplateCreate(TemplateWrite):
    id: str=Field(min_length=1,max_length=100,pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]*$')

class Catalog:
    def __init__(self,o,configured):
        self.o=o;self.db=o.db;self.configured=configured
        self.db.execute("""CREATE TABLE IF NOT EXISTS non1_template_revisions (
            id TEXT NOT NULL,revision INTEGER NOT NULL,definition TEXT NOT NULL,
            fingerprint TEXT NOT NULL,actor TEXT NOT NULL,recorded_at REAL NOT NULL,
            source TEXT NOT NULL,PRIMARY KEY(id,revision))""")

    def keys(self):
        return sorted(set(self.configured)|{r[0] for r in self.db.execute('SELECT DISTINCT id FROM non1_template_revisions')})

    def current(self,key):
        row=self.db.execute('SELECT * FROM non1_template_revisions WHERE id=? ORDER BY revision DESC LIMIT 1',(key,)).fetchone()
        if row:return json.loads(row['definition'])
        check(key in self.configured,'TEMPLATE_NOT_FOUND')
        value=dict(self.configured[key]);value.setdefault('owner',None)
        classification=self.db.execute('SELECT job_id FROM non1_template_jobs WHERE template=?',(key,)).fetchone()
        if classification:value['job_id']=classification[0]
        return value

    def view(self,key):
        value=self.current(key)
        row=self.db.execute('SELECT MAX(revision) FROM non1_template_revisions WHERE id=?',(key,)).fetchone()
        classification=self.db.execute('SELECT version FROM non1_template_jobs WHERE template=?',(key,)).fetchone()
        return dict(id=key,version=digest(value),revision=row[0] or 0,definition=value,
                    classification_version=classification[0] if classification else 0)

    def history(self,key):
        result=self.view(key)
        result['revisions']=[dict(r,definition=json.loads(r['definition'])) for r in self.db.execute('SELECT * FROM non1_template_revisions WHERE id=? ORDER BY revision DESC',(key,))]
        return result

    def save(self,key,value,expected,actor,creating=False):
        from .jobs import Jobs
        try:value=definition(value)
        except InvalidSpecifier:check(False,"INVALID_REQUIREMENTS")
        exists=key in self.keys()
        check(creating or exists,'TEMPLATE_NOT_FOUND')
        old=self.view(key) if exists else None
        if creating and old and expected is None and old['definition']==value:return old
        check(expected==(old['version'] if old else None),'TEMPLATE_VERSION_CONFLICT')
        Jobs(self.o).check(value.get('job_id'),old['definition'].get('job_id') if old else None)
        if old and value==old['definition']:return old
        with self.db:
            revision=old['revision'] if old else 0
            if old and not revision:
                revision=1
                self.db.execute('INSERT INTO non1_template_revisions VALUES (?,?,?,?,?,?,?)',(key,revision,encoded(old['definition']),old['version'],'deployment-config',time.time(),'imported'))
            revision+=1
            self.db.execute('INSERT INTO non1_template_revisions VALUES (?,?,?,?,?,?,?)',(key,revision,encoded(value),digest(value),actor,time.time(),'managed'))
            if value.get('job_id')!=(old['definition'].get('job_id') if old else None):
                version=(old['classification_version'] if old else 0)+1
                self.db.execute('INSERT OR REPLACE INTO non1_template_jobs VALUES (?,?,?)',(key,value.get('job_id'),version))
            self.o.audit(actor,'template.saved',key,dict(revision=revision,fingerprint=digest(value)))
        return self.view(key)

def install(router,state,actor,config):
    @router.get('/job-templates/{id}')
    async def detail(id:str,who=Depends(actor)):
        async with state(who) as (_,o,__):return Catalog(o,config['templates']).history(id)

    @router.post('/job-templates')
    async def create(value:TemplateCreate,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            return Catalog(o,config['templates']).save(value.id,value.definition,value.expected_version,who,True)

    @router.put('/job-templates/{id}')
    async def update(id:str,value:TemplateWrite,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy()
            return Catalog(o,config['templates']).save(id,value.definition,value.expected_version,who)
