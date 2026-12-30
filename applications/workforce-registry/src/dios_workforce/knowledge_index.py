"""Document-scoped observations. Only DiOS may advance the execution state."""
import json
from uuid import uuid4

from fastapi import Depends
from pydantic import Field
from dios_sdk import WorkloadError

from .registry import check, encoded
from .work_api import Strict


class StartIndex(Strict):
    expected_version: int = Field(ge=1, strict=True)
    previous_operation_id: str | None = None


def context(k, id):
    row = k.get(id)
    ref, account = k.reference(row, True)
    check(row['owned'] and row['enabled'], 'INDEX_DOCUMENT_UNAVAILABLE')
    return (row['version'], row['link_id'], account, row['source_id'],
            dict(kind=ref['object_kind'], id=ref['target_id'], version=ref['object_version']))


def latest(r, link, account=None):
    r.db.execute('''CREATE TABLE IF NOT EXISTS non1_index_jobs (
        link TEXT, account TEXT, sequence INTEGER, request_key TEXT UNIQUE, target TEXT,
        observation TEXT, PRIMARY KEY(link,account,sequence))''')
    if account is None:
        return r.db.execute('SELECT 1 FROM non1_index_jobs WHERE link=? LIMIT 1', (link,)).fetchone()
    return r.db.execute('''SELECT * FROM non1_index_jobs WHERE link=? AND account=?
        ORDER BY sequence DESC LIMIT 1''', (link, account)).fetchone()


def observed(job):
    return json.loads(job['observation']) if job and job['observation'] else None


def published_status(r, link, account, current):
    active = current.get('active_generation_id')
    if not active:
        return None
    saved = r.db.execute('''SELECT observation FROM non1_index_jobs
        WHERE link=? AND account=? AND target=? AND observation IS NOT NULL''',
        (link, account, encoded(current['target'])))
    for row in saved:
        status = json.loads(row[0])
        if status.get('state') == 'published' and (status.get('receipt') or {}).get('generation_id') == active:
            return status
    return None


def published(r, link, account, current):
    return published_status(r, link, account, current) is not None


async def work_sources(k, work, department, client, *, with_bindings=False):
    """Select only the employee's active, published documents in this work's spaces."""
    employee = work['employee']
    assignment = k.spaces.employee(employee, department)
    refs = k.r.revision(employee, work['employee_revision'])['knowledge_refs']
    rows = k.r.db.execute("""
        SELECT DISTINCT b.id FROM non1_knowledge_bindings b
        JOIN non1_spaces s ON s.id=b.space_id
        JOIN non1_space_links w ON w.space_id=s.id
        JOIN non1_space_links l ON l.id=b.link_id AND l.space_id=s.id
        JOIN non1_document_state d ON d.id=b.id
        WHERE s.department_id=? AND s.archived=0 AND b.enabled=1 AND b.source_id<>''
          AND d.owned=1 AND d.state='active'
          AND json_extract(w.payload,'$.kind')='work' AND json_extract(w.payload,'$.target_id')=?
          AND json_extract(l.payload,'$.employee_id')=? ORDER BY b.id""",
        (department, work['id'], employee)).fetchall()
    sources = []
    for item in rows:
        if refs and item['id'] not in refs:
            continue
        row = k.get(item['id'])
        link, account = k.reference(row)
        check(link['employee_id']==employee and account==assignment['account'], 'KNOWLEDGE_VIEW_CHANGED')
        if row['source_id'].startswith('library:'):
            from .published_library import request
            saved=k.r.db.execute('SELECT pin FROM non1_library_pins WHERE link_id=?',(link['id'],)).fetchone()
            check(saved and not with_bindings,'LIBRARY_VIEW_CHANGED')
            pin=json.loads(saved['pin'])
            await request(employee,department,op='check',**pin)
            sources.append(dict(source_id=row['source_id'],source_revision=pin['revision'],
                object_ref=dict(kind=link['object_kind'],id=link['target_id'],version=link['object_version']),
                generation_id=pin['generation']))
            continue
        if not latest(k.r, link['id'], account):
            continue
        ref = dict(kind=link['object_kind'], id=link['target_id'], version=link['object_version'])
        current = await client.knowledge_index_target(ref)
        target = current['target']
        status = published_status(k.r, link['id'], account, current)
        check(target['object_ref']==ref and target['source_id']==row['source_id']
              and status is not None, 'KNOWLEDGE_NOT_INDEXED')
        source = dict(source_id=row['source_id'], source_revision=target['source_revision'],
                      object_ref=ref, generation_id=current['active_generation_id'])
        sources.append((source, row, link, account, status) if with_bindings else source)
    return sources


def validate(status, target, prior):
    check(isinstance(status, dict) and status.get('target') == target and status.get('operation_id')
          and status.get('run_id') and type(status.get('version')) is int and status['version'] > 0
          and type(status.get('observed_at')) in (float, int)
          and status.get('state') in {'queued','building','awaiting_approval','verifying','publishing',
                                      'cancel_requested','result_unknown','published','failed','cancelled'},
          'INDEX_STATUS_INVALID')
    if prior:
        check(all(status[k] == prior[k] for k in ('operation_id','run_id')), 'INDEX_STATUS_INVALID')
    if status['state'] == 'published':
        check(status.get('attempt_id') and all((status.get('receipt') or {}).get(k)
              for k in ('generation_id','verification_ref','invocation_id','published_at')), 'INDEX_RECEIPT_INVALID')
    else:
        check('receipt' not in status, 'INDEX_RECEIPT_INVALID')
    if status['state'] == 'failed':
        check((status.get('failure') or {}).get('code'), 'INDEX_STATUS_INVALID')


def install(router, state, actor, client, Knowledge):
    async def index(id, who, start=None):
        async with state(who) as (r,o,a):
            original = context(Knowledge(r,o,a), id)
            version, link, account, source_id, ref = original
            check(not source_id.startswith('library:'),'LIBRARY_INDEX_MANAGED_EXTERNALLY')
            check(not start or start.expected_version == version, 'KNOWLEDGE_VERSION_CONFLICT')
            job = latest(r, link, account)
            prior = observed(job)
        c = client(account)
        error = None
        current = None
        status = None
        try:
            caps = await c.knowledge_capabilities()
            if not {'index.submit','index.status'} <= set(caps.get('operations', [])):
                error = 'INDEX_UNAVAILABLE'
            else:
                current = await c.knowledge_index_target(ref)
                target = current['target']
                check(target['object_ref'] == ref and (not source_id or source_id == target['source_id']),
                      'INDEX_TARGET_CHANGED')
                if start:
                    async with state(who) as (r,o,a):
                        check(context(Knowledge(r,o,a), id) == original, 'KNOWLEDGE_VIEW_CHANGED')
                        job = latest(r, link, account)
                        prior = observed(job)
                        if not job or prior:
                            check((not job and start.previous_operation_id is None) or
                                  (prior and prior['operation_id'] == start.previous_operation_id
                                   and prior['state'] in ('failed','cancelled','published')), 'INDEX_JOB_CHANGED')
                            with r.db:
                                r.db.execute('INSERT INTO non1_index_jobs VALUES (?,?,?,?,?,NULL)',
                                    (link, account, job['sequence']+1 if job else 1, uuid4().hex, encoded(target)))
                            job = latest(r, link, account)
                            prior = None
                    check(json.loads(job['target']) == target, 'INDEX_TARGET_CHANGED')
                    status = await c.submit_knowledge_index(target, idempotency_key=job['request_key'])
                elif prior:
                    status = await c.knowledge_index_status(prior['operation_id'])
                if status is not None:
                    validate(status, json.loads(job['target']), prior)
                    if status['state'] == 'published':
                        current = await c.knowledge_index_target(ref)
                        check(current['target'] == target, 'INDEX_TARGET_CHANGED')
        except (WorkloadError, TimeoutError, OSError) as exc:
            error = ('INDEX_UNAVAILABLE' if getattr(exc, 'code', None) == 'KNOWLEDGE_INDEX_UNAVAILABLE'
                     else 'INDEX_OBSERVATION_STALE')
            status = None

        async with state(who) as (r,o,a):
            k = Knowledge(r,o,a)
            check(context(k, id) == original, 'KNOWLEDGE_VIEW_CHANGED')
            live = latest(r, link, account)
            check((live['request_key'] if live else None) == (job['request_key'] if job else None), 'INDEX_JOB_CHANGED')
            last = observed(live)
            if status:
                validate(status, json.loads(live['target']), last)
                if not last or (status['version'],status['observed_at']) >= (last['version'],last['observed_at']):
                    with r.db:
                        r.db.execute('UPDATE non1_index_jobs SET observation=? WHERE request_key=?',
                                     (encoded(status), live['request_key']))
                    last = status
            active = current and not error and current.get('active_generation_id')
            if active and {'search','search.scoped'}.intersection(caps['operations']):
                source = current['target']['source_id']
                ready = published(r, link, account, current)
                if ready and not source_id:
                    with r.db:
                        r.db.execute('UPDATE non1_knowledge_bindings SET source_id=? WHERE id=? AND link_id=?',
                                     (source,id,link))
            else:
                ready = False
            return dict(status=last, error=error, pending=bool(live and not last), searchable=ready,
                        source_id=source if ready else None)

    @router.get('/knowledge/{id}/index')
    async def status(id: str, who=Depends(actor)):
        return await index(id, who)

    @router.post('/knowledge/{id}/index')
    async def submit(id: str, value: StartIndex, who=Depends(actor)):
        return await index(id, who, value)
