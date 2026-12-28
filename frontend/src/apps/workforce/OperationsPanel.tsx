import {useEffect,useRef,useState} from 'react';
import EmptyState from '../../components/EmptyState';
import PageActions from './PageActions';
import type {Employee} from './EmployeePanel';
import type {Job} from './JobCatalog';
import {duration,operationsPath,percent,settlementLabel,states,type Settlement} from './workModel';
import './work-panel.css';

type Api=<T>(path:string,body?:unknown,method?:string)=>Promise<T>;
type Item={group?:{id:string;title:string;state:string}|null;due_at?:string|null;deadline_status?:string;
  id:string;title:string;status:string;employee:string|null;department_id:string|null;runs:{round_number:number;run_id:string;settlements?:Settlement[];employee_revision?:number|null;job_id?:string|null;timing?:{queue_seconds:number|null;model_wait_seconds:number|null};reported_cost?:{amount:string;unit:string;attempt_id:string;sequence:number;recorded_at:number}|null}[];elapsed_seconds:number|null;taken_over:boolean;takeover_pending:boolean;revision_requests?:number|null};
type Operations={summary:{reconciled_runs?:number;pending_groups?:number;overdue?:number;cost_coverage?:{reported:number;runs:number};
  traced_work:number;untraced_work:number;completion:{completed:number;rate:number|null};elapsed:{measured:number;unknown:number;average_seconds:number|null};takeover:{taken_over:number;pending:number;rate:number|null};rework?:{works?:number|null}|null};items:Item[];total:number;offset:number;limit:number};

export default function OperationsPanel({api,en,employees,jobs,departments,refreshSignal,onTrace}:{api:Api;en:boolean;employees:Employee[];jobs:Job[];departments:{id:string;name:string}[];refreshSignal:unknown;onTrace:(id:string)=>void}){
  const t=(cn:string,english:string)=>en?english:cn;
  const [filters,setFilters]=useState<Record<string,string>>({});const [offset,setOffset]=useState(0);
  const [result,setResult]=useState<{path:string;data?:Operations;error?:string}|null>(null);
  const [exporting,setExporting]=useState(false);const [exportError,setExportError]=useState('');
  const scope=useRef({live:false});
  const path=operationsPath(filters,offset);
  useEffect(()=>{
    let live=true;
    void api<Operations>(path).then(data=>{if(live)setResult({path,data});}).catch(e=>{if(live)setResult({path,error:e.message});});
    return()=>{live=false;};
  },[api,path,refreshSignal]);
  // A download that outlives its filters, session or page is discarded.
  useEffect(()=>{const current={live:true};scope.current=current;return()=>{current.live=false;};},[api,filters]);
  async function download(){
    const current=scope.current;setExporting(true);setExportError('');
    try{
      const blob=await api<Blob>(operationsPath(filters));
      if(!current.live)return;
      if(!(blob instanceof Blob))throw new Error('SERVICE_UNAVAILABLE');
      const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download='work-operations.csv';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(e){if(current.live)setExportError(e instanceof Error?e.message:'SERVICE_UNAVAILABLE');}finally{setExporting(false);}
  }
  // Never show one filter's numbers under another filter.
  const shown=result?.path===path?result:null;const data=shown?.data;const summary=data?.summary;
  return <>
    <PageActions><button disabled={exporting||!data} onClick={()=>void download()}>{exporting?t('导出中…','Exporting…'):t('导出 CSV','Export CSV')}</button></PageActions>
    <form className="work-filters wb-card" aria-label={t('运营筛选','Operations filters')} onSubmit={e=>{e.preventDefault();const next:Record<string,string>={};new FormData(e.currentTarget).forEach((v,k)=>{next[k]=String(v);});setFilters(next);setOffset(0);setExportError('');}}>
      <label>{t('搜索工作','Search work')}<input name="q" maxLength={500} placeholder={t('标题或编号','Title or ID')}/></label>
      <label>{t('状态','Status')}<select name="status"><option value="">{t('全部状态','All states')}</option>{Object.entries(states).map(([id,text])=><option key={id} value={id}>{text[en?1:0]}</option>)}</select></label>
      <label>{t('数字员工','Digital employee')}<select name="employee"><option value="">{t('全部员工','All employees')}</option>{employees.map(e=><option key={e.id} value={e.id}>{e.definition.name}</option>)}</select></label>
      <label>{t('参与岗位','Participating job')}<select name="job_id"><option value="">{t('全部岗位','All jobs')}</option>{jobs.map(j=><option key={j.id} value={j.id}>{j.name}{j.active?'':t('（已停用）',' (retired)')}</option>)}</select></label>
      <label>{t('部门','Department')}<select name="department_id"><option value="">{t('全部部门','All departments')}</option>{departments.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
      <div className="org-filters"><label className="org-checkbox"><input type="checkbox" name="attention" value="true"/>{t('需关注','Needs attention')}</label></div>
      <button type="submit">{t('查询','Apply')}</button>
    </form>
    {shown?.error&&<div role="alert" className="non1-error">{t('运营数据加载失败：','Unable to load operations: ')}{shown.error}</div>}
    {exportError&&<div role="alert" className="non1-error">{t('导出失败：','Export failed: ')}{exportError}</div>}
    {!shown&&<p role="status" className="wb-muted">{t('正在加载…','Loading…')}</p>}
    {data&&summary&&<>
      <div className="non1-grid non1-metrics operations-metrics">
        <article className="wb-card"><span>{t('执行完成率','Execution completion')}</span><strong>{percent(summary.completion.rate)}</strong><small className="wb-muted">{summary.completion.completed} / {summary.traced_work}</small></article>
        <article className="wb-card"><span>{t('平均用时','Average elapsed')}</span><strong>{duration(summary.elapsed.average_seconds,en)}</strong><small className="wb-muted">{t('已计量','Measured')} {summary.elapsed.measured} · {t('未知','Unknown')} {summary.elapsed.unknown}</small></article>
        <article className="wb-card"><span>{t('人工接管率','Takeover rate')}</span><strong>{percent(summary.takeover.rate)}</strong><small className="wb-muted">{summary.takeover.taken_over} / {summary.traced_work} · {t('待确认','Pending')} {summary.takeover.pending}</small></article>
        <article className="wb-card"><span>{t('有结算记录的轮次','Rounds with settlements')}</span>
          <strong>{summary.reconciled_runs??'—'} / {summary.cost_coverage?.runs??'—'}</strong>
          <small className="wb-muted">{t('有会话费用报告','With session cost reports')} {summary.cost_coverage?.reported??'—'}</small>
        </article>
      </div>
      <p className="wb-muted">
        {summary.pending_groups!=null&&<>{t('待汇总复核','Groups awaiting review')} {summary.pending_groups} · </>}
        {summary.overdue!=null&&<>{t('已逾期','Overdue')} {summary.overdue} · </>}
        {t('有返工要求','Revision requested')} {summary.rework?.works??t('未知','Unknown')}
        {summary.untraced_work>0&&<> · {t('无执行记录，未计入比率','Without runs, excluded from rates')} {summary.untraced_work}</>}
      </p>
      {!data.items.length?<EmptyState title={t('暂无运营记录','No operations records')} description={t('当前筛选下没有已执行的工作。','No executed work matches the current filters.')}/>:<div className="org-detail"><div className="org-table-wrap"><table>
        <thead><tr><th>{t('工作','Work')}</th><th>{t('状态','Status')}</th><th>{t('员工 / 部门','Employee / department')}</th><th>{t('用时','Elapsed')}</th><th>{t('人工接管','Takeover')}</th><th>{t('费用与来源','Cost and source')}</th><th>{t('执行追溯','Run trace')}</th></tr></thead>
        <tbody>{data.items.map(x=><tr key={x.id}>
          <td><button className="work-title" onClick={()=>onTrace(x.id)}>{x.title}</button>
            {x.group&&<div><button className="work-title" onClick={()=>onTrace(x.group!.id)}>
              {x.group.state==='awaiting_group_review'?t('待汇总复核','Awaiting review'):x.group.state==='group_needs_revision'?t('汇总需返工','Revision requested'):t('查看汇总','Team result')} · {x.group.title}
            </button></div>}
          </td>
          <td>{states[x.status]?.[en?1:0]||x.status}
            {x.due_at&&<div><small>{x.deadline_status==='overdue'?t('已逾期','Overdue'):x.deadline_status==='late'?t('逾期完成','Completed late'):t('截止','Due')} · {new Date(x.due_at).toLocaleString()}</small></div>}
            <div><small className="wb-muted">{t('返工要求','Revision requests')} {x.revision_requests??t('未知','Unknown')}</small></div></td>
          <td>{employees.find(e=>e.id===x.employee)?.definition.name||x.employee||'—'}<br/><small className="wb-muted">{departments.find(d=>d.id===x.department_id)?.name||x.department_id||'—'}</small></td>
          <td>{x.status==='completed'?duration(x.elapsed_seconds,en):'—'}
            {x.runs.map(r=>r.timing&&<div key={r.round_number}><small className="wb-muted">
              {x.runs.length>1&&`${t('第','Round ')}${r.round_number}${t('轮','')} · `}
              {t('平台排队','Queue')} {duration(r.timing.queue_seconds,en)}<br/>
              {t('模型等待','Model wait')} {duration(r.timing.model_wait_seconds,en)}
            </small></div>)}
          </td>
          <td>{x.takeover_pending?t('待确认','Pending'):x.taken_over?t('已接管','Taken over'):t('无','None')}</td>
          <td>{x.runs.map(r=><div key={r.round_number}>
            {x.runs.length>1&&<small>{t('第','Round ')}{r.round_number}{t('轮','')}</small>}
            {r.settlements?.map((v,i)=><div key={i}><small>{settlementLabel(v,en)}</small></div>)}
            {r.reported_cost&&<small>{t('会话自报（未对账）','Session report (unreconciled)')} · {r.reported_cost.amount} {r.reported_cost.unit} · {new Date(r.reported_cost.recorded_at*1000).toLocaleString()}</small>}
            {!r.settlements?.length&&!r.reported_cost&&t('未知','Unknown')}
          </div>)}</td>
          <td>{x.runs.map(r=><div key={r.round_number}><small>{t('第','Round ')}{r.round_number}{t('轮','')} · {r.job_id?jobs.find(j=>j.id===r.job_id)?.name||r.job_id:t('岗位未知','Unknown job')}{r.employee_revision!=null&&<> · {t('员工配置','Employee revision')} {r.employee_revision}</>}<br/><code>{r.run_id}</code></small></div>)}<button onClick={()=>onTrace(x.id)}>{t('查看工作与成果','View work & results')}</button></td>
        </tr>)}</tbody>
      </table></div></div>}
      {(data.total>data.limit||data.offset>0)&&<div className="non1-actions"><button disabled={!data.offset} onClick={()=>setOffset(Math.max(0,data.offset-data.limit))}>{t('上一页','Previous')}</button><span>{data.items.length?`${data.offset+1}–${data.offset+data.items.length}`:0} / {data.total}</span><button disabled={data.offset+data.limit>=data.total} onClick={()=>setOffset(data.offset+data.limit)}>{t('下一页','Next')}</button></div>}
    </>}
  </>;
}
