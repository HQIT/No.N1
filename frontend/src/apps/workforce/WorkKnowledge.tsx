import {useEffect,useRef,useState} from 'react';
import {citationBlocks,type Citation} from './citationModel';
type Api=<T>(path:string,body?:unknown,method?:string)=>Promise<T>;
type View={api:Api;workId:string;items:Citation[]|null;error:string;busy:boolean};
const message=(e:unknown)=>e instanceof Error&&e.message||'SERVICE_UNAVAILABLE';
export default function WorkKnowledge({api,en,workId,admin,runId,round}:{round?:number;api:Api;en:boolean;workId:string;admin:boolean;runId:string|null}){
  const initial:View={api,workId,items:null,error:'',busy:true};
  const [view,setView]=useState<View>(initial),request=useRef(0);
  const current=view.api===api&&view.workId===workId?view:initial,{items,error,busy}=current;
  const t=(cn:string,english:string)=>en?english:cn;
  useEffect(()=>{const id=++request.current,done=(items:Citation[]|null,error='')=>{if(id===request.current)setView({api,workId,items,error,busy:false});};void api<{items:Citation[]}>(`/work-items/${workId}/knowledge`).then(x=>done(x.items)).catch(e=>done(null,message(e)));},[api,workId]);
  async function refresh(){const id=++request.current,done=(items:Citation[]|null,error='')=>{if(id===request.current)setView({api,workId,items,error,busy:false});};setView(initial);try{await api(`/work-items/${workId}/knowledge/refresh`,{});done((await api<{items:Citation[]}>(`/work-items/${workId}/knowledge`)).items);}catch(e){done(null,message(e));}}
  const blocks=citationBlocks(items||[],round);
  if(round!==undefined&&items&&!blocks.length&&!error)return null;
  return <section className="work-history">
    {round!==undefined&&<h3>{t('本轮检索原文','Retrieved passages')}</h3>}
    {admin&&runId&&<button disabled={busy} onClick={()=>void refresh()}>{t('同步检索出处','Sync retrieval references')}</button>}
    {error&&<p role="alert">{t('出处同步或读取未完成：','Reference sync or read failed: ')}{error}</p>}
    {busy&&!items&&<p role="status">{t('正在读取出处…','Loading references…')}</p>}
    {!busy&&!error&&items?.length===0&&<p>{t('尚无已保存的工具检索出处。','No saved tool retrieval references yet.')}</p>}
    {blocks.map(({key,citation:x,lines})=><article key={key}><div className="work-byline">
      <strong>{x.provenance?.namespace||x.source_id}</strong>
      <span>{t('第','Round ')}{x.round_number}{t(' 轮','')}{x.object_ref&&<> · v{x.object_ref.version}</>}{x.provenance?.version&&<> · {x.provenance.version}</>}</span>
      <span>{x.provenance?.locator?.startsWith('https://')?<a href={x.provenance.locator} target="_blank" rel="noopener noreferrer">{t('查看原文','Open source')}</a>:x.provenance?.locator}</span>
    </div>
    {x.state!=='available'&&<p>{x.state==='source_updated'?t('来源已更新，保留原引用版本','Source updated; original reference retained'):t('来源当前不可访问','Source currently unavailable')}</p>}
    {lines.length>0&&<blockquote>{lines.map((text,i)=><div key={i}>{text}</div>)}</blockquote>}
    </article>)}
  </section>;
}
