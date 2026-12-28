"""Business completion belongs to the upper platform, independent of Run status."""
import hashlib
import json
import re
import time

from .registry import check, digest, encoded, identifier, principal, validate


def snapshot_time(value):
    return value if type(value) in (int,float) and 0<=value<1e11 else None


def run_timing(run):
    """Only closed control-plane observations. A phase is not provider latency."""
    diag=run.get('diagnostics')
    if not isinstance(diag,dict) or diag.get('time_basis')!='control_plane_received':return None
    stages=diag.get('stages')
    if diag.get('attempts_has_more') is not False or not isinstance(stages,list):return None
    queued=None;waits=[];seen=set()
    for stage in stages:
        if not isinstance(stage,dict):return None
        phase=stage.get('phase')
        if phase not in ('claimed','waiting_model'):continue
        epoch=stage.get('epoch')
        if type(epoch) is not int or epoch<1 or (epoch,phase) in seen:return None
        seen.add((epoch,phase))
        if phase=='claimed' and epoch==1:
            start,claim=snapshot_time(run.get('created_at')),snapshot_time(stage.get('started_at'))
            if start is not None and claim is not None and claim>=start:queued=claim-start
        if phase=='waiting_model':
            waits.append(snapshot_time(stage.get('duration_seconds')) if stage.get('clock_anomaly') is False else None)
    wait=sum(waits) if waits and None not in waits else None
    if queued is not None or wait is not None:
        return dict(queue_seconds=queued,model_wait_seconds=wait)


def reported_cost(run):
    """Whitelisted cost of the latest agent-reported session snapshot; None means unknown."""
    usage=run.get('model_usage')
    if not isinstance(usage,dict) or usage.get('evidence_level')!='agent_reported' or usage.get('settlement')!='unreconciled':return None
    items=usage.get('items')
    if not isinstance(items,list) or len(items)>100:return None
    latest=None
    for item in items:
        if not isinstance(item,dict) or (item.get('kind'),item.get('aggregation'))!=('acp_session','session_snapshot'):continue
        attempt,sequence,recorded=item.get('attempt_id'),item.get('sequence'),snapshot_time(item.get('recorded_at'))
        if not isinstance(attempt,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9:._/-]{0,159}',attempt):continue
        if type(sequence) is not int or not 0<=sequence<2**53 or recorded is None:continue
        if latest is None or (recorded,sequence)>(latest['recorded_at'],latest['sequence']):
            latest=dict(attempt_id=attempt,sequence=sequence,recorded_at=recorded,
                        values=item.get('values') if item.get('quality')=='reported' else None)
    # An unusable latest cost stays unknown instead of falling back to an older snapshot.
    values=latest.pop('values') if latest else None
    cost=values.get('cost') if isinstance(values,dict) else None
    if not isinstance(cost,dict):return None
    amount,unit=cost.get('amount'),cost.get('unit')
    if not isinstance(amount,str) or not re.fullmatch(r'(0|[1-9][0-9]{0,17})(\.[0-9]{1,18})?',amount):return None
    if not isinstance(unit,str) or not re.fullmatch(r'[A-Z]{3}',unit):return None
    return dict(latest,amount=amount,unit=unit)


def settlement_rows(run):
    """Keep monetary ledger lines separate across accounts. Never retain proof objects."""
    budget=run.get('consumption_budget')
    if not isinstance(budget,dict) or budget.get('at_limit') is not False:return None
    items=budget.get('items')
    if not isinstance(items,list) or len(items)>100:return None
    rows=[]
    for item in items:
        if not isinstance(item,dict):return None
        unit=item.get('unit')
        if unit=='tokens':continue
        if not isinstance(unit,str) or not re.fullmatch(r'micro:[A-Z]{3}',unit):return None
        attempt=item.get('attempt_id')
        if not isinstance(attempt,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9:._/-]{0,159}',attempt):return None
        actual=item.get('actual');basis=item.get('settlement_basis')
        if item.get('state')=='reserved_unreconciled' and actual is None:
            rows.append(dict(attempt_id=attempt,unit=unit[6:],amount=None,basis=None))
            continue
        if item.get('state')!='settled' or type(actual) is not int or not 0<=actual<=10**15:return None
        whole,fraction=divmod(actual,10**6)
        amount=f'{whole}.{fraction:06d}'.rstrip('0').rstrip('.')
        if basis not in ('provider_statement','operator_reconciliation'):basis=None
        rows.append(dict(attempt_id=attempt,unit=unit[6:],amount=amount,basis=basis))
    return rows or None


class WorkItems:
    """One trusted CLI operation at a time under the Registry process lock."""
    def __init__(self, registry):
        self.registry, self.db = registry, registry.db
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS work_items (
                id TEXT PRIMARY KEY, specification TEXT NOT NULL, reviewer TEXT NOT NULL,
                state TEXT NOT NULL, version INTEGER NOT NULL, employee TEXT, employee_revision INTEGER,
                run_id TEXT, evidence TEXT, decision TEXT);
            CREATE TABLE IF NOT EXISTS work_events (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, work_id TEXT NOT NULL,
                kind TEXT NOT NULL, details TEXT NOT NULL, created REAL NOT NULL);
        ''')
        # Fence older binaries: their first-round key must never address a rework round.
        self.db.execute('BEGIN IMMEDIATE')
        try:
            columns={r[1] for r in self.db.execute('PRAGMA table_info(work_items)')}
            if 'round_number' not in columns:
                check(self.db.execute('PRAGMA user_version').fetchone()[0]==1,'INVALID_WORK_SCHEMA')
                self.db.execute('ALTER TABLE work_items ADD COLUMN round_number INTEGER NOT NULL DEFAULT 1')
                self.db.execute('ALTER TABLE work_items ADD COLUMN round_goal TEXT')
            self.db.execute('''CREATE TABLE IF NOT EXISTS work_rounds (
                work_id TEXT, round_number INTEGER, snapshot TEXT NOT NULL, PRIMARY KEY(work_id,round_number))''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS rework_receipts (
                work_id TEXT, request_key TEXT, request TEXT NOT NULL, receipt TEXT NOT NULL,
                PRIMARY KEY(work_id,request_key))''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS work_groups (
                parent_id TEXT PRIMARY KEY, definition TEXT)''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS work_children (
                parent_id TEXT, child_id TEXT UNIQUE NOT NULL, position INTEGER NOT NULL,
                PRIMARY KEY(parent_id,position))''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS work_takeovers (
                work_id TEXT, round_number INTEGER, request TEXT NOT NULL, status TEXT NOT NULL,
                run_state TEXT, PRIMARY KEY(work_id,round_number))''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS work_handbacks (
                work_id TEXT, request_key TEXT, request TEXT NOT NULL, receipt TEXT NOT NULL,
                PRIMARY KEY(work_id,request_key))''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS work_approvals (
                work_id TEXT, round_number INTEGER, invocation_id TEXT, snapshot TEXT NOT NULL,
                observed REAL NOT NULL, PRIMARY KEY(work_id,round_number,invocation_id))''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS work_approval_sync (
                work_id TEXT, round_number INTEGER, observation TEXT NOT NULL,
                PRIMARY KEY(work_id,round_number))''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS work_compensations (
                source_id TEXT, source_round INTEGER, compensation_id TEXT UNIQUE NOT NULL,
                request TEXT NOT NULL, source_snapshot TEXT NOT NULL, decision TEXT,
                PRIMARY KEY(source_id,source_round))''')
            self.db.execute('PRAGMA user_version=5')
            self.db.commit()
        except BaseException:
            self.db.rollback();raise

    def event(self, work_id, kind, details):
        row=self.db.execute('SELECT round_number FROM work_items WHERE id=?',(work_id,)).fetchone()
        self.db.execute('INSERT INTO work_events(work_id,kind,details,created) VALUES (?,?,?,?)',
                        (work_id, kind, encoded(dict(details,round_number=row[0])), time.time()))

    def get(self, work_id):
        row=self.db.execute('SELECT * FROM work_items WHERE id=?',(work_id,)).fetchone()
        check(row is not None,'WORK_ITEM_NOT_FOUND')
        value=dict(row)
        for field in ('specification','reviewer','evidence','decision'):
            if value[field] is not None: value[field]=json.loads(value[field])
        return value

    def history(self, work_id):
        current=self.get(work_id)
        rounds=[json.loads(r[0]) for r in self.db.execute(
            'SELECT snapshot FROM work_rounds WHERE work_id=? ORDER BY round_number',(work_id,))]
        children=[self.get(r[0]) for r in self.db.execute(
            'SELECT child_id FROM work_children WHERE parent_id=? ORDER BY position',(work_id,))]
        from .interventions import Interventions
        from .compensations import Compensations
        return {'work_item':current,'rounds':rounds+[current],'children':children,
                **Interventions(self).history(work_id),**Compensations(self).history(work_id),'events':[dict(r) for r in self.db.execute(
            'SELECT * FROM work_events WHERE work_id=? ORDER BY sequence',(work_id,))]}

    async def create(self, work_id, title, kind, sample, goal, reviewer=None):
        identifier(work_id);identifier(kind);identifier(sample)
        check(isinstance(title,str) and 0<len(title)<=500,'INVALID_TITLE')
        check(isinstance(goal,str) and 0<len(goal)<=8000,'INVALID_GOAL')
        identity=principal(await reviewer.identity()) if reviewer is not None else None
        spec={'title':title,'kind':kind,'sample':sample,'goal':goal}
        if self.db.execute('SELECT id FROM work_items WHERE id=?',(work_id,)).fetchone():
            old=self.get(work_id)
            check(old['specification']==spec and old['reviewer']==identity,'WORK_ITEM_IDEMPOTENCY_CONFLICT')
            return old
        with self.db:
            self.db.execute("INSERT INTO work_items(id,specification,reviewer,state,version) VALUES (?,?,?,'created',1)",
                            (work_id,encoded(spec),encoded(identity)))
            self.event(work_id,'created',{'reviewer':identity})
        return self.get(work_id)

    def bind(self, work_id, employee, *, expected_version):
        row=self.get(work_id)
        check(row['version']==expected_version,'WORK_ITEM_VERSION_CONFLICT')
        check(not self.db.execute('SELECT 1 FROM work_children WHERE child_id=?',(work_id,)).fetchone(),
              'SPLIT_ASSIGNMENT_FROZEN')
        check(not self.db.execute('SELECT 1 FROM work_compensations WHERE compensation_id=?',(work_id,)).fetchone(),
              'COMPENSATION_ASSIGNMENT_FROZEN')
        check(row['state'] in ('created','bound'),'WORK_ITEM_ALREADY_DISPATCHED')
        actor=self.registry.get(employee)
        check(actor['state']=='active','EMPLOYEE_NOT_ACTIVE')
        identity=json.loads(actor['identity'])
        check(row['reviewer'] is None or identity['subject']!=row['reviewer']['subject'] or identity['issuer']!=row['reviewer']['issuer'],
              'SELF_REVIEW_DENIED')
        check(row['specification']['kind'] in self.registry.revision(employee,actor['active'])['bindings'],
              'WORK_TYPE_UNAVAILABLE')
        with self.db:
            self.db.execute("UPDATE work_items SET state='bound',employee=?,employee_revision=?,version=version+1 WHERE id=?",
                            (employee,actor['active'],work_id))
            self.event(work_id,'bound',{'employee':employee,'revision':actor['active']})
        return self.get(work_id)

    async def dispatch(self, work_id, client, *, expected_version, knowledge_sources=()):
        row=self.get(work_id)
        check(row['version']==expected_version,'WORK_ITEM_VERSION_CONFLICT')
        check(row['state'] in ('bound','dispatching','running'),'WORK_ITEM_NOT_DISPATCHABLE')
        actor=self.registry.get(row['employee'])
        check(principal(await client.identity())==json.loads(actor['identity']),'EMPLOYEE_IDENTITY_MISMATCH')
        if row['run_id'] is not None: return row
        key='workitem-'+digest(work_id if row['round_number']==1 else [work_id,row['round_number']])
        receipt=self.db.execute('SELECT revision FROM submissions WHERE employee=? AND key=?',(row['employee'],key)).fetchone()
        # A durable employee receipt pins the original request after an uncertain response.
        check((receipt['revision'] if receipt else actor['active'])==row['employee_revision'],
              'EMPLOYEE_PUBLICATION_CHANGED')
        if row['state']=='bound':
            with self.db:
                self.db.execute("UPDATE work_items SET state='dispatching' WHERE id=?",(work_id,))
                self.event(work_id,'dispatch_requested',{'key':key})
        spec=row['specification']
        result=await self.registry.submit(row['employee'],spec['kind'],spec['sample'],row['round_goal'] or spec['goal'],key,client,
                                          knowledge_sources=knowledge_sources)
        with self.db:
            self.db.execute("UPDATE work_items SET state='running',run_id=?,version=version+1 WHERE id=?",(result['run_id'],work_id))
            self.event(work_id,'dispatched',{'run_id':result['run_id']})
        return self.get(work_id)

    async def rework(self, work_id, reviewer, employee_client, goal, key, *, expected_version, retry_failed=False):
        identifier(key)
        check(isinstance(goal,str) and 0<len(goal.strip())<=8000,'INVALID_GOAL')
        row=self.get(work_id)
        check(not self.db.execute('SELECT 1 FROM work_groups WHERE parent_id=?',(work_id,)).fetchone(),
              'GROUP_REWORK_REQUIRES_REPLANNING')
        await self.reviewer(row,reviewer)
        request=encoded(dict(goal=goal,expected_version=expected_version,**({'retry_failed':True} if retry_failed else {})))
        old=self.db.execute('SELECT request,receipt FROM rework_receipts WHERE work_id=? AND request_key=?',
                            (work_id,key)).fetchone()
        if old:
            check(old['request']==request,'REWORK_IDEMPOTENCY_CONFLICT')
            return json.loads(old['receipt'])
        check(row['version']==expected_version,'WORK_ITEM_VERSION_CONFLICT')
        if retry_failed:
            check(row['state']=='execution_failed','WORK_ITEM_NOT_FAILED')
            run,_=await self.evidence(row,reviewer)
            check(run['state'] in ('failed','cancelled','canceled'),'EXECUTION_NOT_TERMINAL')
        else:
            check(row['state']=='needs_revision' and row['decision']['decision']=='reject','WORK_ITEM_NOT_RETURNED')
            _,evidence=await self.evidence(row,reviewer)
            check(evidence is not None and evidence==row['evidence'],'REVIEW_EVIDENCE_CHANGED')
        actor=self.registry.get(row['employee'])
        check(actor['state']=='active','EMPLOYEE_NOT_ACTIVE')
        definition=self.registry.revision(row['employee'],actor['active'])
        check(row['specification']['kind'] in definition['bindings'],'WORK_TYPE_UNAVAILABLE')
        await validate(definition,employee_client,json.loads(actor['identity']))
        with self.db:
            self.db.execute('INSERT INTO work_rounds VALUES (?,?,?)',(work_id,row['round_number'],encoded(row)))
            self.db.execute("""UPDATE work_items SET state='bound',version=version+1,
                round_number=round_number+1,round_goal=?,employee_revision=?,run_id=NULL,evidence=NULL,decision=NULL
                WHERE id=?""",(goal,actor['active'],work_id))
            receipt=self.get(work_id)
            self.event(work_id,'retry_created' if retry_failed else 'rework_created',{'key':key,'previous_round':row['round_number'],
                'previous_run_id':row['run_id'],'employee_revision':actor['active'],'goal':goal})
            self.db.execute('INSERT INTO rework_receipts VALUES (?,?,?,?)',(work_id,key,request,encoded(receipt)))
        return receipt

    async def reviewer(self, row, client):
        check(row['reviewer'] is not None,'APPLICATION_REVIEW_POLICY_REQUIRED')
        check(principal(await client.identity())==row['reviewer'],'REVIEWER_IDENTITY_MISMATCH')

    async def evidence(self, row, client):
        run=await client.get(row['run_id'])
        check(run['id']==row['run_id'],'RUN_IDENTITY_MISMATCH')
        if run['state']!='succeeded': return run,None
        check(bool(run.get('artifacts')),'RESULT_EVIDENCE_REQUIRED')
        if getattr(self,'require_result_artifact',False):
            check(any(a.get('kind')=='result' for a in run['artifacts']),'RESULT_EVIDENCE_REQUIRED')
        refs=[]
        for artifact in run['artifacts']:
            blob=await client.artifact(row['run_id'],artifact['id'])
            check(len(blob)==artifact['size'] and hashlib.sha256(blob).hexdigest()==artifact['digest'],
                  'ARTIFACT_INTEGRITY_FAILED')
            refs.append({k:artifact[k] for k in ('id','digest','size')})
        return run,{'run_id':run['id'],'artifacts':sorted(refs,key=lambda v:v['id'])}

    async def observe(self, work_id, client, *, expected_version):
        row=self.get(work_id)
        check(row['version']==expected_version,'WORK_ITEM_VERSION_CONFLICT')
        check(row['state'] in ('running','awaiting_confirmation','execution_failed'),'WORK_ITEM_NOT_OBSERVABLE')
        await self.reviewer(row,client)
        # Timeout or denied access leaves the business state unchanged.
        run,evidence=await self.evidence(row,client)
        state='awaiting_confirmation' if evidence else ('execution_failed' if run['state'] in ('failed','cancelled','canceled') else 'running')
        return self.record_observation(row,run,state,evidence)

    def record_observation(self,row,run,state,evidence):
        work_id=row['id']
        cost=reported_cost(run);timing=run_timing(run);settlements=settlement_rows(run)
        last=self.db.execute("SELECT details FROM work_events WHERE work_id=? AND kind='observed' ORDER BY sequence DESC LIMIT 1",(work_id,)).fetchone()
        last=json.loads(last[0]) if last else {}
        changed=state!=row['state'] or evidence!=row['evidence']
        if last.get('run_id')!=run['id']:last={}
        if changed or cost!=last.get('reported_cost') or timing!=last.get('timing') or settlements!=last.get('settlements'):
            with self.db:
                # A new metric snapshot alone is recorded without changing the business version.
                if changed:
                    self.db.execute('UPDATE work_items SET state=?,evidence=?,version=version+1 WHERE id=?',
                        (state,encoded(evidence) if evidence else None,work_id))
                self.event(work_id,'observed',dict(run_id=run['id'],run_state=run['state'],evidence=evidence,
                    **({'settlements':settlements} if settlements else {}),
                    **({'timing':timing} if timing else {}),**({'reported_cost':cost} if cost else {})))
        return self.get(work_id)

    async def confirm(self, work_id, client, decision, note, *, expected_version):
        check(decision in ('accept','reject'),'INVALID_DECISION')
        check(isinstance(note,str) and 0<len(note.strip())<=4000,'REVIEW_NOTE_REQUIRED')
        row=self.get(work_id)
        await self.reviewer(row,client)
        value={'decision':decision,'note':note,'reviewer':row['reviewer']}
        if row['decision'] is not None:
            check(row['decision']==value and row['version'] in (expected_version,expected_version+1),'DECISION_CONFLICT')
            return row
        check(row['version']==expected_version,'WORK_ITEM_VERSION_CONFLICT')
        check(row['state']=='awaiting_confirmation','WORK_ITEM_NOT_READY_FOR_CONFIRMATION')
        run,evidence=await self.evidence(row,client)
        check(evidence is not None and evidence==row['evidence'],'REVIEW_EVIDENCE_CHANGED')
        with self.db:
            self.db.execute('UPDATE work_items SET state=?,decision=?,version=version+1 WHERE id=?',
                ('confirmed' if decision=='accept' else 'needs_revision',encoded(value),work_id))
            self.event(work_id,'human_decision',dict(value,evidence_digest=digest(evidence)))
        return self.get(work_id)
