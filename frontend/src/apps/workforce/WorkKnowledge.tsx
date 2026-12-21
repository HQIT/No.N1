import {useEffect,useState} from 'react';
type Api=<T>(path:string,body?:unknown,method?:string)=>Promise<T>;
type Citation={round_number:number;invocation_id:string;source_id:string;state:string;source_revision?:number;excerpts?:string[];provenance?:{locator?:string};object_ref?:{kind:string;id:string;version:number}};
export default function WorkKnowledge({api,en,workId,admin,runId}:{api:Api;en:boolean;workId:string;admin:boolean;runId:string|null}){
  const [items,setItems]=useState<Citation[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const t=(cn:string,english:string)=>en?english:cn;
  useEffect(()=>{let live=true;void api<{items:Citation[]}>(`/work-items/${workId}/knowledge`).then(x=>{if(live)setItems(x.items);}).catch(e=>{if(live)setError(e.message);});return()=>{live=false;};},[api,workId]);
  async function refresh(){setBusy(true);setError('');try{await api(`/work-items/${workId}/knowledge/refresh`,{});setItems((await api<{items:Citation[]}>(`/work-items/${workId}/knowledge`)).items);}catch(e){setError(e instanceof Error?e.message:'SERVICE_UNAVAILABLE');}finally{setBusy(false);}}
  return <section className="work-history"><h3>{t('知识库检索出处','Knowledge retrieval references')}</h3><p className="wb-muted">{t('保留员工工具实际返回的资料出处，按执行轮次追溯。具体结论引用哪些资料，以成果正文为准。','References returned by employee tools, retained per execution round. Consult the result for citations supporting each conclusion.')}</p>
    {admin&&runId&&<button disabled={busy} onClick={()=>void refresh()}>{t('同步检索出处','Sync retrieval references')}</button>}
    {error&&<p role="alert">{t('出处同步或读取未完成：','Reference sync or read failed: ')}{error}</p>}
    {!items.length&&<p>{t('尚无已保存的工具检索出处。','No saved tool retrieval references yet.')}</p>}
    {items.map(x=><article key={`${x.round_number}:${x.invocation_id}:${x.source_id}`}><strong>{t('第','Round ')}{x.round_number}{t('轮 · ',' · ')}{x.source_id}</strong><p>{x.state==='available'?t('来源可用','Source available'):x.state==='source_updated'?t('来源已更新，保留原引用版本','Source updated; original reference retained'):t('来源当前不可访问','Source currently unavailable')}</p>{x.object_ref&&<p>{t('引用版本','Referenced version')} {x.object_ref.version} · {x.provenance?.locator}</p>}{x.excerpts?.map((text,i)=><blockquote key={i}>{text}</blockquote>)}</article>)}
  </section>;
}
