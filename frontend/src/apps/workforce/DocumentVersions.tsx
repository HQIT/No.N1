import {useEffect,useState} from 'react';
type Api=<T>(path:string,body?:unknown,method?:string)=>Promise<T>;
export default function DocumentVersions({api,id,spaceId,active,en}:{api:Api;id:string;spaceId:string;active:boolean;en:boolean}){
 const [items,setItems]=useState<{number:number;link_id:string;name:string;created_at:number}[]>([]),[error,setError]=useState('');
 useEffect(()=>{let live=true;void api<{items:typeof items}>('/knowledge/'+id+'/versions').then(x=>{if(live)setItems(x.items);}).catch(e=>{if(live)setError(e.message);});return()=>{live=false;};},[api,id]);
 async function download(link:string,name:string){try{const blob=await api<Blob>(`/spaces/${spaceId}/links/${link}/download`);const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){setError(e instanceof Error?e.message:'SERVICE_UNAVAILABLE');}}
 return <section>{error&&<p role="alert">{error}</p>}{items.map(x=><article className="wb-card non1-work" key={x.number}><div><strong>v{x.number} · {x.name}</strong><p className="wb-muted">{new Date(x.created_at*1000).toLocaleString()}</p></div>{active&&<button onClick={()=>void download(x.link_id,x.name)}>{en?'Download':'下载此版本'}</button>}</article>)}</section>;
}
