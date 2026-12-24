import {useEffect,useRef,useState} from 'react';
import {groupCitations,type Citation} from './citationModel';
type Api=<T>(path:string,body?:unknown,method?:string)=>Promise<T>;
type View={api:Api;workId:string;items:Citation[]|null;error:string;busy:boolean};
const message=(e:unknown)=>e instanceof Error&&e.message||'SERVICE_UNAVAILABLE';
export default function WorkKnowledge({api,en,workId,admin,runId}:{api:Api;en:boolean;workId:string;admin:boolean;runId:string|null}){
  const initial:View={api,workId,items:null,error:'',busy:true};
  const [view,setView]=useState<View>(initial),request=useRef(0);
  const current=view.api===api&&view.workId===workId?view:initial,{items,error,busy}=current;
  const t=(cn:string,english:string)=>en?english:cn;
  useEffect(()=>{const id=++request.current,done=(items:Citation[]|null,error='')=>{if(id===request.current)setView({api,workId,items,error,busy:false});};void api<{items:Citation[]}>(`/work-items/${workId}/knowledge`).then(x=>done(x.items)).catch(e=>done(null,message(e)));},[api,workId]);
  async function refresh(){const id=++request.current,done=(items:Citation[]|null,error='')=>{if(id===request.current)setView({api,workId,items,error,busy:false});};setView({...current,error:'',busy:true});try{await api(`/work-items/${workId}/knowledge/refresh`,{});done((await api<{items:Citation[]}>(`/work-items/${workId}/knowledge`)).items);}catch(e){done(items,message(e));}}
  return <section className="work-history"><h3>{t('知识库检索出处','Knowledge retrieval references')}</h3><p className="wb-muted">{t('保留员工工具实际返回的资料出处，按执行轮次追溯。具体结论引用哪些资料，以成果正文为准。','References returned by employee tools, retained per execution round. Consult the result for citations supporting each conclusion.')}</p>
    {admin&&runId&&<button disabled={busy} onClick={()=>void refresh()}>{t('同步检索出处','Sync retrieval references')}</button>}
    {error&&<p role="alert">{t('出处同步或读取未完成：','Reference sync or read failed: ')}{error}</p>}
    {busy&&!items&&<p role="status">{t('正在读取出处…','Loading references…')}</p>}
    {!busy&&!error&&items?.length===0&&<p>{t('尚无已保存的工具检索出处。','No saved tool retrieval references yet.')}</p>}
    {groupCitations(items||[]).map(({key,citation:x,invocations})=><article key={key}><strong>{t('第','Round ')}{x.round_number}{t('轮 · ',' · ')}{x.source_id}</strong><p>{x.state==='available'?t('来源可用','Source available'):x.state==='source_updated'?t('来源已更新，保留原引用版本','Source updated; original reference retained'):t('来源当前不可访问','Source currently unavailable')}</p>{x.object_ref&&<p>{t('引用版本','Referenced version')} {x.object_ref.version} · {x.provenance?.locator}</p>}{x.excerpts?.map((text,i)=><blockquote key={i}>{text}</blockquote>)}<details><summary>{t('检索调用次数：','Retrieval invocations: ')}{invocations.length}{t('，查看调用 ID',' · view invocation IDs')}</summary><ul>{invocations.map(id=><li key={id}><code>{id}</code></li>)}</ul></details></article>)}
  </section>;
}
