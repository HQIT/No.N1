"""Enterprise job catalog. Job classification never grants execution authority."""
import hashlib
from uuid import uuid4
from fastapi import Depends
from pydantic import Field
from .registry import check, encoded
from .service import Strict

class Job(Strict):
    name: str=Field(min_length=1,max_length=120)
    responsibilities: str=Field(min_length=1,max_length=2000)
    requirements: str=Field(default='',max_length=2000)
    active: bool=True
    expected_version: int=Field(default=0,ge=0)

class TemplateJob(Strict):
    job_id: str|None=None
    expected_version: int=Field(ge=0)

class Jobs:
    def __init__(self, organization):
        self.o=organization; self.db=organization.db
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS non1_jobs (
            id TEXT PRIMARY KEY,name TEXT NOT NULL,responsibilities TEXT NOT NULL,
            requirements TEXT NOT NULL,active INTEGER NOT NULL,version INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS non1_template_jobs (
            template TEXT PRIMARY KEY,job_id TEXT,version INTEGER NOT NULL);
        """)

    def all(self):
        return [dict(x) for x in self.db.execute('SELECT * FROM non1_jobs ORDER BY rowid')]

    def check(self, id, previous=None):
        if id is None:return
        row=self.db.execute('SELECT * FROM non1_jobs WHERE id=?',(id,)).fetchone()
        check(row is not None,'JOB_NOT_FOUND')
        check(row['active'] or id==previous,'JOB_INACTIVE')

    def save(self, value, actor, id=None):
        with self.db:
            old=self.db.execute('SELECT * FROM non1_jobs WHERE id=?',(id,)).fetchone() if id else None
            check(id is None or old is not None,'JOB_NOT_FOUND')
            check(value.expected_version==(old['version'] if old else 0),'JOB_VERSION_CONFLICT')
            if id:
                self.db.execute('UPDATE non1_jobs SET name=?,responsibilities=?,requirements=?,active=?,version=version+1 WHERE id=?',(value.name,value.responsibilities,value.requirements,value.active,id))
            else:
                id='job-'+uuid4().hex
                self.db.execute('INSERT INTO non1_jobs VALUES (?,?,?,?,?,1)',(id,value.name,value.responsibilities,value.requirements,value.active))
            self.o.audit(actor,'job.saved',id,value.model_dump())
        return dict(self.db.execute('SELECT * FROM non1_jobs WHERE id=?',(id,)).fetchone())

    def template(self, key, definitions):
        check(key in definitions,'TEMPLATE_NOT_FOUND')
        value=dict(definitions[key]); value.setdefault('owner',None)
        row=self.db.execute('SELECT * FROM non1_template_jobs WHERE template=?',(key,)).fetchone()
        if row:value['job_id']=row['job_id']
        return value

    def templates(self, definitions):
        result=[]
        for key in definitions:
            value=self.template(key,definitions)
            row=self.db.execute('SELECT version FROM non1_template_jobs WHERE template=?',(key,)).fetchone()
            result.append(dict(id=key,version=hashlib.sha256(encoded(value).encode()).hexdigest(),
                job_id=value.get('job_id'),classification_version=row[0] if row else 0,
                **{f:value[f] for f in ('name','role','responsibilities','capability_refs','knowledge_refs')},work_types=list(value['bindings'])))
        return result


def install(router,state,actor,config):
    @router.post('/jobs')
    async def create(value:Job,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy();return Jobs(o).save(value,who)

    @router.put('/jobs/{id}')
    async def update(id:str,value:Job,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy();return Jobs(o).save(value,who,id)

    @router.put('/job-templates/{id}/job')
    async def classify(id:str,value:TemplateJob,who=Depends(actor)):
        async with state(who) as (_,o,access):
            access.require_hierarchy();jobs=Jobs(o)
            check(id in config['templates'],'TEMPLATE_NOT_FOUND');jobs.check(value.job_id)
            old=o.db.execute('SELECT version FROM non1_template_jobs WHERE template=?',(id,)).fetchone()
            check(value.expected_version==(old[0] if old else 0),'TEMPLATE_VERSION_CONFLICT')
            with o.db:
                o.db.execute('INSERT OR REPLACE INTO non1_template_jobs VALUES (?,?,?)',(id,value.job_id,value.expected_version+1))
                o.audit(who,'template.job-assigned',id,value.model_dump())
            return next(x for x in jobs.templates(config['templates']) if x['id']==id)
