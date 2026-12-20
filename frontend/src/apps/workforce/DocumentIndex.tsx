import {useEffect, useRef, useState} from 'react';

type Api = <T>(path:string, body?:unknown, method?:string)=>Promise<T>;
const phases = {
  queued:['排队中','Queued'], awaiting_approval:['等待审批','Awaiting approval'],
  building:['构建中','Building'], verifying:['验证中','Verifying'], publishing:['发布中','Publishing'],
  cancel_requested:['正在取消','Cancelling'], cancelled:['已取消','Cancelled'],
  result_unknown:['结果待确认','Outcome unknown'], failed:['失败','Failed'], published:['已发布','Published'],
};
type Job = {state:keyof typeof phases;operation_id:string;observed_at:number;failure?:{code:string}};
type View = {status:Job|null;searchable:boolean;pending:boolean;source_id:string|null;error:string|null};

export default function DocumentIndex({api,id,version,en,onReady}:{
  api:Api;id:string;version:number;en:boolean;onReady:(source:string)=>void;
}) {
  const [view,setView] = useState<View>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const request = useRef(0);
  const ready = useRef(onReady);
  useEffect(()=>{ready.current=onReady;},[onReady]);
  const path = '/knowledge/'+id+'/index';
  const job = view?.status;
  const terminal = job && ['published','failed','cancelled'].includes(job.state);
  const t = (zh:string,english:string)=>en?english:zh;

  useEffect(()=>{
    let live=true;
    const counter=request;
    const seq=++request.current;
    void api<View>(path).then(result=>{
      if(!live || seq!==request.current)return;
      setView(result);
      if(result.source_id)ready.current(result.source_id);
    }).catch(()=>{if(live && seq===request.current)setError('INDEX_OBSERVATION_STALE');});
    return ()=>{live=false;counter.current++;};
  },[api,path,version]);

  async function refresh(start:boolean){
    const seq=++request.current;
    setBusy(true);
    try {
      const result=await api<View>(path,start?{expected_version:version,previous_operation_id:job?.operation_id}:undefined);
      if(seq!==request.current)return;
      setError('');
      setView(result);
      if(result.source_id)ready.current(result.source_id);
    } catch {
      if(seq===request.current)setError('INDEX_OBSERVATION_STALE');
    } finally {if(seq===request.current)setBusy(false);}
  }
  const problem=error||view?.error;
  const unavailable=problem==='INDEX_UNAVAILABLE';
  const label=job?phases[job.state][en?1:0]:view?.pending?t('提交待确认','Submission unconfirmed'):
    !view?(error?'':t('读取中…','Loading…')):t('未建索引','Not indexed');
  return <section className="kb-index">
    <div aria-live="polite">
      <strong>{t('资料索引','Document index')}</strong>
      <span>{unavailable?t('未配置索引服务','Index service not configured'):label}</span>
      {!problem&&view?.searchable&&<span>{t('可检索','Searchable')}</span>}
      {job?.failure&&<small>{job.failure.code}</small>}
      {job&&<small>{t('最近状态','Last observed')} · {new Date(job.observed_at*1000).toLocaleString()}</small>}
      {problem&&!unavailable&&<small>{t('状态待确认，请刷新','Status unavailable. Refresh to check.')}</small>}
    </div>
    <div>
      <button disabled={busy} onClick={()=>void refresh(false)}>{t('刷新状态','Refresh status')}</button>
      {view&&!problem&&(!job||terminal)&&<button className="wb-primary" disabled={busy} onClick={()=>void refresh(true)}>
        {view.pending?t('确认提交结果','Reconcile submission'):!job?t('建立索引','Build index'):
          job.state==='published'?t('重新建立','Rebuild'):t('重试','Retry')}
      </button>}
    </div>
  </section>;
}
