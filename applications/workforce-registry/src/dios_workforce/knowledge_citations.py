"""Persist verified Runtime retrieval references by work round; no content cache."""
import asyncio
import hashlib
import json,time
from fastapi import Depends
from .work_api import Board,Strict
from .registry import check,encoded
from .knowledge import Knowledge
from dios_sdk import WorkloadError

class Refresh(Strict):
    pass

async def excerpts(client, payload):
    obj = payload['object_ref']
    if hasattr(client, 'knowledge_excerpts'):
        check(payload['snapshot_id'] == payload['descriptor']['digest'], 'KNOWLEDGE_SNAPSHOT_CHANGED')
        for pos in payload['selectors']:
            start, end = pos.get('start'), pos.get('end')
            check(pos.get('type') == 'TextPositionSelector' and type(start) is int and type(end) is int
                  and 0 <= start < end, 'KNOWLEDGE_LOCATION_INVALID')
        return await client.knowledge_excerpts(obj, payload['snapshot_id'], payload['selectors'])
    raw = await client.download_object(obj['kind'], obj['id'], obj['version'])
    check('sha256:'+hashlib.sha256(raw).hexdigest() == payload['snapshot_id']
          == payload['descriptor']['digest'], 'KNOWLEDGE_SNAPSHOT_CHANGED')
    text = raw.decode('utf-8')
    result = []
    for pos in payload['selectors']:
        start, end = pos.get('start'), pos.get('end')
        check(pos.get('type') == 'TextPositionSelector' and type(start) is int and type(end) is int
              and 0 <= start < end <= len(text), 'KNOWLEDGE_LOCATION_INVALID')
        result.append(text[start:end])
    return result


def table(r):
    r.db.execute('''CREATE TABLE IF NOT EXISTS non1_work_citations (
    work_id TEXT NOT NULL,round_number INTEGER NOT NULL,invocation_id TEXT NOT NULL,
    source_id TEXT NOT NULL,binding_id TEXT NOT NULL,payload TEXT NOT NULL,recorded_at REAL NOT NULL,
    PRIMARY KEY(work_id,round_number,invocation_id,source_id))''')

def install(router,state,actor,client,*,semantic=None, citation_state=None):
    def scoped(who,work_id):
        return citation_state(who,work_id) if citation_state else state(who)
    from .access import AccessDenied
    def require_evidence(work_id,access):
        if semantic is not None and not semantic.can_cite(work_id,access):
            raise AccessDenied('SEMANTIC_EVIDENCE_REQUIRED')
    @router.post('/work-items/{work_id}/knowledge/refresh')
    async def refresh(work_id:str,value:Refresh,who=Depends(actor)):
        async with scoped(who,work_id) as (r,o,a):
            require_evidence(work_id,a)
            b=Board(r,o,a);row=b.get(work_id,True);check(row['employee'] and row['run_id'],'WORK_EXECUTION_REQUIRED')
            a.require_employee(o,row['employee']);c=client(o.assignment(row['employee'])['account'])
            k=Knowledge(r,o,a);table(r);bindings=[]
            for raw in r.db.execute('SELECT * FROM non1_knowledge_bindings WHERE enabled=1'):
                try:
                    binding=k.get(raw['id']);ref,_=k.reference(binding)
                    if ref['employee_id']==row['employee']:bindings.append((binding,ref))
                except Exception as exc:
                    from .registry import RegistryError
                    if not isinstance(exc,(AccessDenied,RegistryError)):raise
        calls=await c.tools(row['run_id']);check(not calls.get('at_limit'),'TOOL_HISTORY_LIMIT_REACHED')
        pending=[]
        run_sources=None
        for call in calls.get('items',[]):
            if call.get('state')!='succeeded' or call.get('permission',{}).get('action')!='knowledge.search':continue
            detail=await c.tool(row['run_id'],call['id'])
            check(detail.get('run_id')==row['run_id'] and detail.get('id')==call['id'] and detail.get('state')=='succeeded' and detail.get('permission',{}).get('action')=='knowledge.search','TOOL_BINDING_MISMATCH')
            result_ref=detail.get('result_object_ref');check(isinstance(result_ref,dict),'TOOL_RESULT_REFERENCE_UNAVAILABLE')
            blob=await c.download_object(result_ref['kind'],result_ref['id'],result_ref['version'])
            try:result=json.loads(blob)
            except (ValueError,UnicodeError):check(False,'KNOWLEDGE_RESULT_INVALID')
            check(isinstance(result,dict) and not result.get('isError') and isinstance(result.get('content'),list),'KNOWLEDGE_RESULT_INVALID')
            for block in result.get('content',[]):
                if not isinstance(block,dict) or block.get('type')!='text':continue
                try:document=json.loads(block['text'])
                except (ValueError,KeyError):continue
                if not isinstance(document,dict) or document.get('contract') not in ('dios.knowledge/v1','dios.knowledge/v2'):continue
                indexed = document['contract']=='dios.knowledge/v2'
                if indexed:
                    check(document.get('receipt_id')==call['id'] and document.get('read_mode') in ('direct','indexed'),
                          'KNOWLEDGE_RESULT_INVALID')
                check(isinstance(document.get('items'),list),'KNOWLEDGE_RESULT_INVALID')
                for item in document.get('items',[]):
                    check(isinstance(item,dict) and all(key in item for key in ('source_id','source_revision','object_ref','provenance','descriptor')),'KNOWLEDGE_RESULT_INVALID')
                    matched=next(((x,ref) for x,ref in bindings if x['source_id']==item.get('source_id') and item.get('object_ref')==dict(kind=ref['object_kind'],id=ref['target_id'],version=ref['object_version'])),None)
                    if not matched:continue
                    binding,ref=matched
                    payload=dict(source_id=item['source_id'],source_revision=item['source_revision'],object_ref=item['object_ref'],provenance=item['provenance'],descriptor=item['descriptor'],run_id=row['run_id'],attempt_id=detail['attempt_id'],session_id=detail['session_id'],result_object_ref=result_ref,employee_id=row['employee'])
                    if indexed:
                        passages=item.get('passages')
                        check(isinstance(passages,list) and 0<len(passages)<=20 and
                              all(isinstance(p,dict) and isinstance(p.get('selector'),dict) for p in passages)
                              and isinstance(item.get('descriptor'),dict) and item['descriptor'].get('digest'),
                              'KNOWLEDGE_RESULT_INVALID')
                        if document['read_mode']=='indexed':
                            args=detail.get('arguments')
                            check(isinstance(args,dict),'KNOWLEDGE_RESULT_INVALID')
                            if 'sources' not in args:
                                check(args.get('read_mode')=='indexed' and 'source_limit' not in args,'KNOWLEDGE_RESULT_INVALID')
                                if run_sources is None:
                                    run=await c.get(row['run_id'])
                                    check(run.get('id')==row['run_id'] and isinstance(run.get('sample'),dict),'TOOL_BINDING_MISMATCH')
                                    run_sources=run['sample'].get('knowledge_sources')
                            sources=args.get('sources',run_sources)
                            check(item.get('generation_id') and isinstance(sources,list)
                                  and any(all(s.get(k)==item[k] for k in ('source_id','source_revision','object_ref','generation_id'))
                                          for s in sources if isinstance(s,dict)), 'KNOWLEDGE_RESULT_INVALID')
                            payload['generation_id']=item['generation_id']
                        payload.update(snapshot_id=item.get('snapshot_id'),selectors=[
                            {key:p['selector'].get(key) for key in ('type','start','end')} for p in passages])
                        check(await excerpts(c,payload)==[p.get('text') for p in passages], 'KNOWLEDGE_RESULT_INVALID')
                    pending.append((call['id'],binding['id'],payload))
        async with scoped(who,work_id) as (r,o,a):
            require_evidence(work_id,a)
            current=Board(r,o,a).get(work_id,True);check(current['version']==row['version'] and current['run_id']==row['run_id'],'WORK_ITEM_VERSION_CONFLICT')
            k=Knowledge(r,o,a);table(r)
            for binding,ref in bindings:
                now=k.get(binding['id']);now_ref,now_account=k.reference(now,version_link=ref['id'] if binding['owned'] else None)
                check(now['enabled'] and now['version']==binding['version'] and now_ref==ref and now_account==o.assignment(row['employee'])['account'],'KNOWLEDGE_VIEW_CHANGED')
            with r.db:
                for invocation,binding_id,payload in pending:
                    old=r.db.execute('SELECT payload FROM non1_work_citations WHERE work_id=? AND round_number=? AND invocation_id=? AND source_id=?',(work_id,row['round_number'],invocation,payload['source_id'])).fetchone()
                    check(not old or old[0]==encoded(payload),'CITATION_RECEIPT_CONFLICT')
                    r.db.execute('INSERT OR IGNORE INTO non1_work_citations VALUES (?,?,?,?,?,?,?)',(work_id,row['round_number'],invocation,payload['source_id'],binding_id,encoded(payload),time.time()))
                o.audit(who,'work.citations-refreshed',work_id,dict(round_number=row['round_number'],citations=len(pending)))
            return dict(recorded=len(pending),round_number=row['round_number'])

    @router.get('/work-items/{work_id}/knowledge')
    async def history(work_id:str,who=Depends(actor)):
        from .registry import RegistryError
        isolated=(AccessDenied,RegistryError,WorkloadError,TimeoutError,OSError)
        receipt=('run_id','attempt_id','session_id','result_object_ref')
        async with scoped(who,work_id) as (r,o,a):
            require_evidence(work_id,a)
            Board(r,o,a).get(work_id);k=Knowledge(r,o,a);table(r);items=[];rows=[];reads={}
            for row in r.db.execute('SELECT * FROM non1_work_citations WHERE work_id=? ORDER BY round_number,recorded_at',(work_id,)):
                payload=json.loads(row['payload']);key=None
                try:
                    binding=k.get(row['binding_id']);historical=None
                    if binding['owned']:
                        obj=payload['object_ref']
                        historical=r.db.execute('SELECT link_id FROM non1_document_versions WHERE document_id=? AND object_kind=? AND object_id=? AND object_version=?',(binding['id'],obj['kind'],obj['id'],obj['version'])).fetchone()
                        check(historical is not None,'DOCUMENT_VERSION_NOT_FOUND')
                    else:check(binding['source_id']==payload['source_id'],'CITATION_SOURCE_CHANGED')
                    ref,account=k.reference(binding,version_link=historical['link_id'] if historical else None)
                    check(binding['enabled'],'KNOWLEDGE_BINDING_DISABLED');check(ref['employee_id']==payload['employee_id'],'CITATION_EMPLOYEE_CHANGED');check(payload['object_ref']==dict(kind=ref['object_kind'],id=ref['target_id'],version=ref['object_version']),'CITATION_REFERENCE_CHANGED')
                    # Receipt metadata differs per invocation but never affects the remote reads.
                    key=encoded([binding['id'],binding['version'],ref,account,{x:v for x,v in payload.items() if x not in receipt}])
                    if payload['source_id'].startswith('library:'):
                        saved=r.db.execute('SELECT pin FROM non1_library_pins WHERE link_id=?',(ref['id'],)).fetchone()
                        check(saved and json.loads(saved['pin'])==dict(id=payload['source_id'][8:],
                              revision=payload['source_revision'],generation=payload.get('generation_id')),'CITATION_REFERENCE_CHANGED')
                        binding['department_id']=k.spaces.get(binding['space_id'])['department_id']
                    reads.setdefault(key,(dict(binding),dict(ref),account,payload))
                except isolated:pass
                rows.append((row,payload,key))
        limit=asyncio.Semaphore(4);locks={x[3]['source_id']:asyncio.Lock() for x in reads.values()}
        # Request-local reuse keeps SDK contract negotiation off the per-source path.
        # Each client has one borrower and never crosses an execution account.
        idle={}
        async def read(binding,ref,account,payload):
            async with locks[payload['source_id']],limit:
                pool=idle.setdefault(account,[])
                try:
                    c=pool.pop() if pool else client(account)
                    if payload['source_id'].startswith('library:'):
                        from .published_library import request
                        items=(await request(payload['employee_id'],binding['department_id'],op='list'))['items']
                        live=next((d for d in items if 'library:'+d['id']==payload['source_id']),None)
                        if not live or live['revision']<payload['source_revision']:return None
                        if live['revision']==payload['source_revision'] and (
                                live['generation']!=payload['generation_id'] or 'sha256:'+live['digest']!=payload['snapshot_id']):
                            return None
                        source=dict(revision=live['revision'],object_ref=payload['object_ref'])
                    else:
                        source=await c.knowledge_source(payload['source_id'])
                    obj=payload['object_ref']
                    if 'selectors' not in payload or getattr(c,'download_checks_version',False) is not True:
                        await c.object_version(obj['kind'],obj['id'],obj['version'])
                    extra={'excerpts':await excerpts(c,payload)} if 'selectors' in payload else {}
                    pool.append(c)
                    return 'available' if source['revision']==payload['source_revision'] and source['object_ref']==obj else 'source_updated',extra
                except isolated:return None
        results=dict(zip(reads,await asyncio.gather(*(read(*x) for x in reads.values()),return_exceptions=True)))
        for result in results.values():
            if isinstance(result,BaseException):raise result
        snapshots=[reads[key][:3] for key,result in results.items() if result]
        for row,payload,key in rows:
            state_value,extra=results.get(key) or ('unavailable',{});payload.update(extra)
            items.append(dict(round_number=row['round_number'],invocation_id=row['invocation_id'],recorded_at=row['recorded_at'],state=state_value,**(payload if state_value!='unavailable' else {'source_id':row['source_id']})))
        async with scoped(who,work_id) as (r,o,a):
            require_evidence(work_id,a)
            Board(r,o,a).get(work_id);k=Knowledge(r,o,a)
            for binding,ref,account in snapshots:
                now=k.get(binding['id']);now_ref,now_account=k.reference(now,version_link=ref['id'] if binding['owned'] else None)
                check(now['enabled'] and now['version']==binding['version'] and now_ref==ref and now_account==account,'KNOWLEDGE_VIEW_CHANGED')
            return dict(items=items)
