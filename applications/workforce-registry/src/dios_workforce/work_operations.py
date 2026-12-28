"""Read-only operations view over locally recorded work facts; never contacts DiOS."""
import csv
import io
import json
import time
from datetime import datetime
from functools import cache
from fastapi import Depends, Query
from fastapi.responses import Response
from .registry import RegistryError
from .work_api import Board

ATTENTION={'execution_failed','takeover_pending','awaiting_human','dispatching','unknown'}
COLUMNS=('id','title','status','employee','department_id','runs','completed','elapsed_seconds','taken_over','takeover_pending','cost','revision_requests','group','due_at','deadline_status')


def cell(value):
    if value is None:return 'unknown'
    if not isinstance(value,str):return json.dumps(value,ensure_ascii=False)
    # Spreadsheets may evaluate these prefixes, including after leading whitespace.
    risky=value.startswith(('\t','\r','\n')) or value.lstrip().startswith(tuple('=+-@＝＋－＠'))
    return "'"+value if risky else value


def export_csv(items):
    out=io.StringIO(newline='');writer=csv.writer(out,quoting=csv.QUOTE_ALL)
    writer.writerow(COLUMNS)
    writer.writerows([cell(x[k]) for k in COLUMNS] for x in items)
    return out.getvalue().encode('utf-8-sig')


def deadline_status(due,completed,end,now):
    if not due:return 'unknown'
    try:
        dt=datetime.fromisoformat(due.replace('Z','+00:00'))
        if dt.tzinfo is None:return 'unknown'
        deadline=dt.timestamp()
    except (ValueError,OverflowError,OSError):return 'unknown'
    if not completed:return 'overdue' if now>deadline else 'pending'
    if end is None:return 'unknown'
    return 'late' if end>deadline else 'on_time'


def summarize(b,views,attention=False,job_id='',q=''):
    @cache
    def visible_group(id):
        row=b.work.get(id)
        if b.visible(row):
            return dict(id=id,title=row['specification']['title'],state=row['state'])

    @cache
    def job(employee,revision):
        try:return b.r.revision(employee,revision).get('job_id')
        except RegistryError as exc:
            if str(exc)!='REVISION_NOT_FOUND':raise
            return None

    db=b.r.db;started={};ended={};revisions={};observations={};items=[];untraced=0
    for x in db.execute("""SELECT work_id,kind,details,created FROM work_events
            WHERE kind IN ('dispatched','observed','completion_condition_met','human_decision') ORDER BY sequence"""):
        if x['kind']=='dispatched':started.setdefault(x['work_id'],x['created'])
        elif x['kind']=='observed':
            details=json.loads(x['details'])
            metrics=dict(reported_cost=details.get('reported_cost'))
            if 'settlements' in details:metrics['settlements']=details['settlements']
            if 'timing' in details:metrics['timing']=details['timing']
            observations[x['work_id'],details.get('run_id')]=metrics
        else:
            decision=json.loads(x['details']).get('decision')
            if decision=='accept':ended[x['work_id']]=x['created']
            elif decision=='reject' and x['kind']=='human_decision':revisions[x['work_id']]=revisions.get(x['work_id'],0)+1
    now=time.time();pending_groups=set()
    parents={row['child_id']:row['parent_id'] for row in db.execute('SELECT child_id,parent_id FROM work_children')}
    group_ids=set(parents.values())
    for view in views:
        id=view['id']
        if id in group_ids:continue
        group=visible_group(parents[id]) if id in parents else None
        if q and q.casefold() not in (view['specification']['title']+' '+id).casefold():
            if not group or q.casefold() not in (group['title']+' '+group['id']).casefold():continue
        rounds=[json.loads(x[0]) for x in db.execute('SELECT snapshot FROM work_rounds WHERE work_id=? ORDER BY round_number',(id,))]
        runs=[dict(round_number=x['round_number'],run_id=x['run_id'],**observations.get((id,x['run_id']),dict(reported_cost=None)),
                   employee_revision=x.get('employee_revision'),job_id=job(x['employee'],x.get('employee_revision')))
              for x in rounds+[view] if x['run_id']]
        # A job selects the whole work item, even when a later round used another job.
        if job_id and not any(x['job_id']==job_id for x in runs):continue
        if not runs:
            if not attention:untraced+=1
            continue
        traced={x['round_number'] for x in runs}
        takeovers={x['status'] for x in db.execute('SELECT round_number,status FROM work_takeovers WHERE work_id=?',(id,))
                   if x['round_number'] in traced}
        completed=view['status']=='completed';start,end=started.get(id),ended.get(id)
        due=(view['metadata'] or {}).get('due_at')
        deadline=deadline_status(due,completed,end,now)
        group_state=group['state'] if group else None
        if group_state=='awaiting_group_review':pending_groups.add(group['id'])
        if (attention and view['status'] not in ATTENTION and 'pending' not in takeovers
                and deadline!='overdue' and group_state not in ('awaiting_group_review','group_needs_revision')):continue
        elapsed=end-start if completed and start is not None and end is not None and end>=start else None
        items.append(dict(id=id,title=view['specification']['title'],status=view['status'],employee=view['employee'],
            group=group,due_at=due,deadline_status=deadline,
            department_id=b.department(view),runs=runs,completed=completed,elapsed_seconds=elapsed,
            taken_over=bool(takeovers & {'owned','handed_back'}),takeover_pending='pending' in takeovers,cost=None,
            revision_requests=revisions.get(id,0)))
    total=len(items);completed=sum(x['completed'] for x in items);taken=sum(x['taken_over'] for x in items)
    known=[x['elapsed_seconds'] for x in items if x['elapsed_seconds'] is not None]
    return dict(traced_work=total,untraced_work=untraced,
        reconciled_runs=sum(any(v['amount'] is not None for v in r.get('settlements',())) for x in items for r in x['runs']),
        pending_groups=len(pending_groups),overdue=sum(x['deadline_status']=='overdue' for x in items),
        cost_coverage=dict(reported=sum(r['reported_cost'] is not None for x in items for r in x['runs']),
                           runs=sum(len(x['runs']) for x in items)),
        completion=dict(completed=completed,rate=completed/total if total else None),
        elapsed=dict(measured=len(known),unknown=completed-len(known),average_seconds=sum(known)/len(known) if known else None),
        takeover=dict(taken_over=taken,pending=sum(x['takeover_pending'] for x in items),rate=taken/total if total else None),
        rework=dict(works=sum(x['revision_requests']>0 for x in items)),
        cost=dict(status='unknown',value=None)),items


def install(router,state,actor):
    @router.get('/work-operations')
    async def operations(q:str=Query('',max_length=500),status:str='',employee:str='',department_id:str='',job_id:str='',
                         attention:bool=False,offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access)
            summary,items=summarize(b,b.selected('',status,employee,department_id),attention,job_id,q)
            return dict(summary=summary,items=items[offset:offset+limit],total=len(items),offset=offset,limit=limit)

    @router.get('/work-operations/export')
    async def export(q:str=Query('',max_length=500),status:str='',employee:str='',department_id:str='',job_id:str='',
                     attention:bool=False,who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access)
            _,items=summarize(b,b.selected('',status,employee,department_id),attention,job_id,q)
            return Response(export_csv(items),media_type='text/csv',
                headers={'Content-Disposition':'attachment; filename="work-operations.csv"','Cache-Control':'no-store'})
