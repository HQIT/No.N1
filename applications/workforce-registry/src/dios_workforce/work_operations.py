"""Read-only operations view over locally recorded work facts; never contacts DiOS."""
import json
from fastapi import Depends, Query
from .work_api import Board


def department(b,view):
    if view['metadata']:return view['metadata']['department_id']
    row=b.r.db.execute('SELECT department_id FROM non1_assignments WHERE employee=?',(view['employee'],)).fetchone()
    return row[0] if row else None


def selected(b,q,status,employee,department_id):
    # Same visibility and filter semantics as GET /work-items.
    for x in b.r.db.execute('SELECT id FROM work_items ORDER BY rowid DESC').fetchall():
        row=b.work.get(x[0])
        if not b.visible(row):continue
        view=b.view(row)
        if q and q.casefold() not in (row['specification']['title']+' '+row['id']).casefold():continue
        if status and view['status']!=status:continue
        if employee and row['employee']!=employee:continue
        if department_id and department(b,view)!=department_id:continue
        yield view


def summarize(b,views):
    db=b.r.db;started={};ended={};items=[];untraced=0
    for x in db.execute("""SELECT work_id,kind,details,created FROM work_events
            WHERE kind IN ('dispatched','completion_condition_met','human_decision') ORDER BY sequence"""):
        if x['kind']=='dispatched':started.setdefault(x['work_id'],x['created'])
        elif json.loads(x['details']).get('decision')=='accept':ended[x['work_id']]=x['created']
    for view in views:
        id=view['id']
        rounds=[json.loads(x[0]) for x in db.execute('SELECT snapshot FROM work_rounds WHERE work_id=? ORDER BY round_number',(id,))]
        runs=[dict(round_number=x['round_number'],run_id=x['run_id']) for x in rounds+[view] if x['run_id']]
        if not runs:
            untraced+=1
            continue
        traced={x['round_number'] for x in runs}
        takeovers={x['status'] for x in db.execute('SELECT round_number,status FROM work_takeovers WHERE work_id=?',(id,))
                   if x['round_number'] in traced}
        completed=view['status']=='completed';start,end=started.get(id),ended.get(id)
        elapsed=end-start if completed and start is not None and end is not None and end>=start else None
        items.append(dict(id=id,title=view['specification']['title'],status=view['status'],employee=view['employee'],
            department_id=department(b,view),runs=runs,completed=completed,elapsed_seconds=elapsed,
            taken_over=bool(takeovers-{'pending'}),takeover_pending='pending' in takeovers,cost=None))
    total=len(items);completed=sum(x['completed'] for x in items);taken=sum(x['taken_over'] for x in items)
    known=[x['elapsed_seconds'] for x in items if x['elapsed_seconds'] is not None]
    return dict(traced_work=total,untraced_work=untraced,
        completion=dict(completed=completed,rate=completed/total if total else None),
        elapsed=dict(measured=len(known),unknown=completed-len(known),average_seconds=sum(known)/len(known) if known else None),
        takeover=dict(taken_over=taken,pending=sum(x['takeover_pending'] for x in items),rate=taken/total if total else None),
        cost=dict(status='unknown',value=None)),items


def install(router,state,actor):
    @router.get('/work-operations')
    async def operations(q:str=Query('',max_length=500),status:str='',employee:str='',department_id:str='',
                         offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),who=Depends(actor)):
        async with state(who) as (r,o,access):
            b=Board(r,o,access)
            summary,items=summarize(b,selected(b,q,status,employee,department_id))
            return dict(summary=summary,items=items[offset:offset+limit],total=len(items),offset=offset,limit=limit)
