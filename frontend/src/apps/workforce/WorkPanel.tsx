import {useCallback,useEffect,useState} from 'react';
import DetailTabs from '../../components/DetailTabs';
import Drawer from '../../components/Drawer';
import EmptyState from '../../components/EmptyState';
import WorkAnswer,{PreviousAnswer} from './WorkAnswer';
import WorkKnowledge from './WorkKnowledge';
import {WorkSpaces} from './SpacePanel';
import PageActions from './PageActions';
import type {Employee} from './EmployeePanel';
import {states,workEventLabel} from './workModel';
import './work-panel.css';

type Api=<T>(path:string,body?:unknown,method?:string)=>Promise<T>;
type Department={can_manage?:boolean;id:string;name:string;active:number};
type Artifact={id:string;digest:string;size:number};
type Work={id:string;version:number;state:string;raw_state:string;status:string;employee:string|null;run_id:string|null;round_number:number;round_goal:string|null;
  specification:{title:string;goal:string;kind:string;sample:string};evidence:{artifacts:Artifact[]}|null;decision:{decision:string;note:string;actor?:string;mode?:string}|null;
  read_only:boolean;metadata:{department_id:string;completion:string;due_at:string|null;observed_at:number|null;observation_error:string|null}|null};
type Detail={work_item:Work;rounds:Work[];events:{sequence:number;kind:string;created:number;details:Record<string,unknown>}[];relations:{id:string;relation:string;title?:string;employee?:string;round_number?:number;status?:string}[]};
type Listing={items:Work[];total:number;offset:number;limit:number};
const messages:Record<string,string>={WORK_ITEM_VERSION_CONFLICT:'工作已变化，请刷新后再操作。',WORK_DEPARTMENT_MISMATCH:'请选择工作所属部门的员工。',EMPLOYEE_NOT_ACTIVE:'请先启用该数字员工。',UPSTREAM_UNCONFIRMED:'执行服务暂时不可达，保留最近已确认的状态。',ARTIFACT_INTEGRITY_FAILED:'成果校验未通过，工作尚未完成。',RESULT_EVIDENCE_REQUIRED:'执行已结束，但尚未取得可校验的成果。',EMPLOYEE_PUBLICATION_CHANGED:'员工配置已变化，请重新分派后提交。',LEGACY_WORK_READ_ONLY:'历史工作保留原有操作方式，此处提供查询。'};

export default function WorkPanel({api,en,admin,employees,departments,refreshSignal,initialWork=''}:{initialWork?:string;api:Api;en:boolean;admin:boolean;employees:Employee[];departments:Department[];refreshSignal:unknown}){
  const t=(cn:string,english:string)=>en?english:cn;
  const [list,setList]=useState<Listing>({items:[],total:0,offset:0,limit:50});
  const [detailTab,setDetailTab]=useState('work');
  const [query,setQuery]=useState('');const [detail,setDetail]=useState<Detail|null>(null);
  const [creating,setCreating]=useState(false);const [busy,setBusy]=useState(false);const [error,setError]=useState('');
  const [key,setKey]=useState(()=>crypto.randomUUID());const [dirty,setDirty]=useState(false);
  const load=useCallback(async()=>setList(await api<Listing>('/work-items'+(query?'?'+query:''))),[api,query]);
  useEffect(()=>{let live=true;void api<Listing>('/work-items'+(query?'?'+query:'')).then(x=>{if(live)setList(x);}).catch(e=>{if(live)setError(e.message);});return()=>{live=false;};},[api,query,refreshSignal]);
  useEffect(()=>{if(!initialWork)return;let live=true;void api<Detail>('/work-items/'+encodeURIComponent(initialWork)).then(x=>{if(live)setDetail(d=>d||x);}).catch(e=>{if(live)setError(e.message);});return()=>{live=false;};},[api,initialWork]);
  const label=(s:string)=>states[s]?.[en?1:0]||s;
  const active=employees.filter(e=>e.state==='active');
  async function perform(fn:()=>Promise<void>){if(busy)return;setBusy(true);setError('');try{await fn();await load();}catch(e){setError(e instanceof Error?e.message:'SERVICE_UNAVAILABLE');}finally{setBusy(false);}}
  async function open(id:string){await perform(async()=>{setDetail(await api<Detail>('/work-items/'+id));setDetailTab('work');});}
  function close(){if(busy)return;if(dirty&&!window.confirm(t('放弃尚未保存的修改？','Discard unsaved changes?')))return;setCreating(false);setDetail(null);setDirty(false);setError('');}
  async function act(action:string,body:Record<string,unknown>={}){if(!detail)return;const id=detail.work_item.id;await perform(async()=>{try{setDetail(await api<Detail>(`/work-items/${id}/${action}`,{expected_version:detail.work_item.version,...body}));setDirty(false);}catch(e){setDetail(await api<Detail>('/work-items/'+id));throw e;}});}
  const alert=error&&<div role="alert" className="non1-error">{en?error:messages[error]||error}</div>;
  const row=detail?.work_item;
  const isGroup=(w:Work)=>['coordinating','awaiting_group_review','group_confirmed','group_needs_revision'].includes(w.state);
  const group=row&&isGroup(row);
  const parts=detail?.relations.filter(x=>x.relation==='child')||[];
  const parent=detail?.relations.find(x=>x.relation==='parent');
  const groupLabel=(w:Work)=>w.state==='awaiting_group_review'?t('待客户应用复核','Awaiting review in client app'):label(w.status);
  const when=(v:number|null|undefined)=>v?new Date(v*1000).toLocaleString():t('尚未观测','Not observed');
  return <>
    <PageActions>{admin&&<button className="wb-primary" disabled={busy} onClick={()=>{setKey(crypto.randomUUID());setCreating(true);setDirty(false);setError('');}}>{t('新建工作','New work')}</button>}</PageActions>
    {!detail&&!creating&&alert}
    <form className="work-filters wb-card" aria-label={t('工作筛选','Work filters')} onSubmit={e=>{e.preventDefault();const p=new URLSearchParams();new FormData(e.currentTarget).forEach((v,k)=>{if(v)p.set(k,String(v));});setQuery(p.toString());}}>
      <label>{t('搜索工作','Search work')}<input name="q" placeholder={t('标题或编号','Title or ID')}/></label>
      <label>{t('状态','Status')}<select name="status"><option value="">{t('全部状态','All states')}</option>{Object.keys(states).map(s=><option key={s} value={s}>{label(s)}</option>)}</select></label>
      <label>{t('数字员工','Digital employee')}<select name="employee"><option value="">{t('全部员工','All employees')}</option>{employees.map(e=><option key={e.id} value={e.id}>{e.definition.name}</option>)}</select></label>
      <label>{t('部门','Department')}<select name="department_id"><option value="">{t('全部部门','All departments')}</option>{departments.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
      <button type="submit">{t('查询','Apply')}</button>
    </form>
    <p className="wb-muted">{t('当前筛选','Current filter')} · {list.total} {t('项工作','work items')}</p>
    {list.items.length===0?<EmptyState title={t('暂无工作','No work yet')} description={t('新建工作后分派给已启用的数字员工，在这里查看进度和成果。','Create work and assign an active digital employee, then follow progress and results here.')}/>:<div className="work-list">{list.items.map(w=><article className="wb-card work-row" key={w.id}>
      <div><button className="work-title" onClick={()=>void open(w.id)}>{w.specification.title}</button><p>{isGroup(w)?t('多岗位汇总','Team result'):<>{employees.find(e=>e.id===w.employee)?.definition.name||w.employee||t('尚未分派','Unassigned')} · {t('第','Round ')}{w.round_number}{t('轮','')}</>} · {groupLabel(w)}</p><small className="wb-muted">{t('最近观测：','Last observation: ')}{when(w.metadata?.observed_at)}{w.metadata?.observation_error?' · '+t('观测过期','Observation stale'):''}{!w.metadata?' · '+t('历史记录','Historical record'):''}</small></div>
      <button disabled={busy} onClick={()=>void open(w.id)}>{w.evidence?t('查看成果','View result'):t('查看工作','View work')}</button>
    </article>)}</div>}
    {list.total>list.limit&&<div className="non1-actions"><button disabled={!list.offset} onClick={()=>{const p=new URLSearchParams(query);p.set('offset',String(Math.max(0,list.offset-list.limit)));setQuery(p.toString());}}>{t('上一页','Previous')}</button><span>{list.offset+1}–{Math.min(list.offset+list.limit,list.total)}</span><button disabled={list.offset+list.limit>=list.total} onClick={()=>{const p=new URLSearchParams(query);p.set('offset',String(list.offset+list.limit));setQuery(p.toString());}}>{t('下一页','Next')}</button></div>}
    {creating&&<Drawer title={t('新建工作','New work')} closeLabel={t('关闭','Close')} busy={busy} onClose={close} footer={<><button disabled={busy} onClick={close}>{t('取消','Cancel')}</button><button className="wb-primary" type="submit" form="create-work" disabled={busy}>{t('创建','Create')}</button></>}>
      {alert}<form id="create-work" className="non1-form" onChange={()=>setDirty(true)} onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);const due=String(f.get('due_at')||'');void perform(async()=>{const result=await api<Detail>('/work-items',{key,title:f.get('title'),goal:f.get('goal'),department_id:f.get('department_id'),work_type:f.get('work_type'),sample:f.get('sample'),completion:f.get('completion'),due_at:due?new Date(due).toISOString():null});setCreating(false);setDirty(false);setDetail(result);setDetailTab('work');});}}><fieldset disabled={busy}>
        <label>{t('工作标题','Title')}<input name="title" required maxLength={500}/></label>
        <label>{t('工作目标','Goal')}<textarea name="goal" required maxLength={8000} rows={4}/></label>
        <label>{t('所属部门','Department')}<select name="department_id" required><option value="">{t('选择部门','Select department')}</option>{departments.filter(d=>d.active&&d.can_manage!==false).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label>{t('工作类型','Work type')}<input name="work_type" required maxLength={120} placeholder={t('员工已配置的工作类型','A configured employee work type')}/></label>
        <label>{t('登记输入引用','Registered input reference')}<input name="sample" required maxLength={120}/></label><small className="wb-muted">{t('填写执行服务中已登记的输入编号。','Use an input ID registered with the execution service.')}</small>
        <label>{t('完成条件','Completion condition')}<select name="completion"><option value="result">{t('成果校验通过后完成','Complete after result verification')}</option><option value="manual">{t('成果需要人工确认','Require human confirmation')}</option></select></label>
        <label>{t('期望完成时间（可选）','Due date (optional)')}<input name="due_at" type="datetime-local"/></label>
      </fieldset></form>
    </Drawer>}
    {row&&detail&&<Drawer title={row.specification.title} closeLabel={t('关闭','Close')} busy={busy} onClose={close} footer={<button disabled={busy} onClick={close}>{t('关闭','Close')}</button>}>
      {alert}<DetailTabs label={t('工作详情','Work details')} tabs={[{id:'work',label:t('工作成果','Result')},{id:'sources',label:t('检索出处','Sources')},{id:'events',label:t('执行详情','Execution')}]} value={detailTab} onChange={setDetailTab}>
      <div className="work-result" hidden={detailTab!=='work'}>
        {group?<div className="work-byline"><strong>{t('多岗位汇总','Team result')} · {parts.length}</strong><span>{groupLabel(row)}</span></div>:<div className="work-byline"><strong>{employees.find(e=>e.id===row.employee)?.definition.name||row.employee||t('尚未分派','Unassigned')}</strong>
          <span>{t('第','Round ')}{row.round_number}{t(' 轮','')} · {label(row.status)}</span>
        </div>}
        {parent&&<button className="work-title" onClick={()=>void open(parent.id)}>← {parent.title||t('返回汇总','Team result')}</button>}
        {row.metadata?.observation_error&&<p role="status">{t('观测过期，当前展示最近已确认状态。','Observation is stale. Showing the last confirmed state.')}</p>}
        {!group&&row.evidence&&<WorkAnswer api={api} en={en} workId={row.id} round={row.round_number}/>}
        <section className="work-goal"><h3>{t('工作要求','Goal')}</h3><p>{row.round_goal||row.specification.goal}</p></section>
        {group&&<>
          {row.decision&&<section className="work-goal">
            <h3>{workEventLabel('group_human_decision',row.decision,en)}</h3>
            <p>{row.decision.note}</p>
          </section>}
          {parts.map(x=><section key={x.id} className="work-part">
            <div className="work-byline"><strong>{employees.find(e=>e.id===x.employee)?.definition.name}</strong>
              <button className="work-title" onClick={()=>void open(x.id)}>{x.title} →</button>
              <span>{label(x.status||'unknown')}</span>
            </div>
            {x.status==='completed'&&x.round_number&&<WorkAnswer api={api} en={en} workId={x.id} round={x.round_number}/>}
          </section>)}
        </>}
        {!group&&row.evidence&&detailTab==='work'&&<WorkKnowledge api={api} en={en} workId={row.id} round={row.round_number} admin={false} runId={row.run_id}/>}
      {admin&&!row.read_only&&<section className="work-operations">
        {row.state==='coordinating'&&parts.length>0&&parts.every(x=>x.status==='completed')&&<button className="wb-primary" disabled={busy} onClick={()=>void act('collect')}>{t('汇总成果','Collect results')}</button>}
        {['created','bound'].includes(row.state)&&<form className="non1-form" onSubmit={e=>{e.preventDefault();void act('assign',{employee:new FormData(e.currentTarget).get('employee')});}}><label>{t('分派员工','Assign employee')}<select name="employee" required defaultValue={row.employee||''}><option value="">{t('选择已启用员工','Choose an active employee')}</option>{active.filter(e=>e.assignment.department_id===row.metadata?.department_id).map(e=><option key={e.id} value={e.id}>{e.definition.name}</option>)}</select></label><button disabled={busy}>{t('保存分派','Save assignment')}</button>{active.length===0&&<small>{t('请先在数字员工页面完成启用。','Activate a digital employee first.')}</small>}</form>}
        {['bound','dispatching'].includes(row.state)&&<button className="wb-primary" disabled={busy} onClick={()=>void act('dispatch')}>{row.state==='dispatching'?t('继续提交对账','Reconcile submission'):t('开始执行','Start execution')}</button>}
        {row.state==='confirmed'&&row.run_id&&<button disabled={busy} onClick={()=>void act('refresh')}>{t('更新费用记录','Refresh costs')}</button>}
        {['running','awaiting_confirmation','execution_failed'].includes(row.state)&&<button disabled={busy} onClick={()=>void act('refresh')}>{t('更新执行状态','Update execution state')}</button>}
        {row.state==='awaiting_confirmation'&&row.metadata?.completion==='manual'&&<p role="status">{t('等待客户应用中的业务确认。处理结果会关联到此工作。','Awaiting business confirmation in the customer application. The decision will be linked to this work.')}</p>}
        {row.state==='needs_revision'&&<p role="status">{t('等待客户应用补充返工目标并提交回复。','Awaiting a revised goal and reply from the customer application.')}</p>}
        {row.state==='execution_failed'&&<form className="non1-form" onChange={()=>setDirty(true)} onSubmit={e=>{e.preventDefault();void act('retry',{key:`round-${row.round_number+1}-v${row.version}`,goal:new FormData(e.currentTarget).get('goal')});}}><label>{t('重试目标','Retry goal')}<textarea name="goal" required maxLength={8000}/></label><button disabled={busy}>{t('创建下一轮','Create next round')}</button></form>}
      </section>}
      </div>
      {detailTab==='sources'&&group&&parts.map(x=><section className="work-part" key={x.id}><h3>{x.title}</h3><WorkKnowledge api={api} en={en} workId={x.id} admin={false} runId={null} round={x.round_number}/></section>)}
      {detailTab==='sources'&&!group&&<WorkKnowledge api={api} en={en} workId={row.id} admin={admin&&!row.read_only} runId={row.run_id}/>}
      {detailTab==='events'&&<div className="work-summary">
      {!group&&<>
      <dl><dt>{t('工作编号','Work ID')}</dt><dd>{row.id}</dd><dt>{t('登记输入','Registered input')}</dt><dd>{row.specification.sample}</dd><dt>{t('完成条件','Completion condition')}</dt><dd>{row.metadata?.completion==='result'?t('成果校验通过','Verified result'):row.metadata?.completion==='manual'?t('人工确认','Human confirmation'):t('沿用历史配置','Historical configuration')}</dd><dt>{t('期望完成时间','Due date')}</dt><dd>{row.metadata?.due_at?new Date(row.metadata.due_at).toLocaleString():t('未设置','Not set')}</dd><dt>{t('最近观测','Last observation')}</dt><dd>{when(row.metadata?.observed_at)}</dd></dl>
      <WorkSpaces api={api} en={en} workId={row.id}/>
      <section className="work-history"><h3>{t('执行轮次','Rounds')}</h3>{detail.rounds.map(r=><article key={r.round_number}><h4>{t('第','Round ')}{r.round_number}{t('轮','')} · {label(r.status)}</h4>{r.round_number!==row.round_number&&<><p>{r.round_goal||r.specification.goal}</p>{r.evidence&&<PreviousAnswer api={api} en={en} workId={row.id} round={r.round_number}/>}</>}<code>{r.run_id?t('执行编号 ','Run ')+r.run_id:t('尚未执行','Not dispatched')}</code>{r.decision&&r.decision.mode!=='result'&&<p>{r.decision.note} · {r.decision.actor||t('历史确认','Historical decision')}</p>}{!!r.evidence?.artifacts.length&&<details><summary>{t('原始文件','Files')} ({r.evidence.artifacts.length})</summary>{r.evidence.artifacts.map((a,i)=><div className="work-artifact" key={a.id}><button disabled={busy} onClick={()=>void perform(async()=>{const blob=await api<Blob>(`/work-items/${row.id}/rounds/${r.round_number}/artifacts/${encodeURIComponent(a.id)}`);const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download=a.id+'.bin';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);})}>{t('下载文件','Download file')} {i+1} · {a.size} B</button><small>{a.id} · SHA-256 {a.digest}</small></div>)}</details>}</article>)}</section>
      </>}
      {detail.relations.length>0&&<section><h3>{t('关联工作','Related work')}</h3>{detail.relations.map(x=><button key={x.relation+x.id} onClick={()=>void open(x.id)}>{x.title||x.id}</button>)}</section>}
      <div className="work-events"><h3>{t('事件记录','Events')}</h3>{detail.events.length===0&&<p>{t('暂无事件记录。','No events recorded.')}</p>}{detail.events.map(e=><p key={e.sequence}><time>{when(e.created)}</time> · {workEventLabel(e.kind,e.details,en)}</p>)}</div></div>}</DetailTabs>
    </Drawer>}
  </>;
}
