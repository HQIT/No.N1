import {useEffect,useState} from 'react';
import Drawer from '../../components/Drawer';
import type {Employee} from './EmployeePanel';
type Publication={id:string;name:string;collection:string;revision:number;generation:string};
export type VersionTarget={library?:string;id:string;version:number;space:{id:string;department_id:string;version:number};employee_id:string};
type Api=<T>(path:string,body?:unknown,method?:string)=>Promise<T>;
export default function DocumentUpload({api,en,spaces,employees,onClose,onSaved,revision}:{api:Api;en:boolean;spaces:{id:string;name:string;can_manage:boolean}[];employees:Employee[];onClose:()=>void;onSaved:()=>Promise<void>;revision?:VersionTarget}){
 const t=(zh:string,eng:string)=>en?eng:zh;
 const [space,setSpace]=useState<{id:string;department_id:string;version:number}|null>(revision?.space||null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[key,setKey]=useState(()=>crypto.randomUUID());
 const [employee,setEmployee]=useState(revision?.employee_id||''),[docs,setDocs]=useState<Publication[]>([]),[remote,setRemote]=useState(!!revision?.library);
 useEffect(()=>{
  let live=true;
  setDocs([]);
  if(!space||!employee||!remote)return;
  void api<{items:Publication[]}>('/knowledge/library/items?'+new URLSearchParams({space_id:space.id,employee_id:employee}))
   .then(({items})=>{if(live)setDocs(items.filter(d=>!revision||d.id===revision.library));})
   .catch(()=>{if(live)setError(t('知识库不可用','Library unavailable'));});
  return ()=>{live=false;};
 },[space,employee,remote,api,revision]);
 async function choose(id:string){setEmployee('');setSpace(null);if(!id)return;setBusy(true);setError('');try{setSpace(await api('/spaces/'+id));}catch(e){setError(e instanceof Error?e.message:'SERVICE_UNAVAILABLE');}finally{setBusy(false);}}
 return <Drawer title={remote?t('关联知识中台资料','Link published document'):revision?t('上传新版本','Upload new version'):t('上传资料','Upload document')} closeLabel={t('关闭','Close')} busy={busy} onClose={onClose} footer={<><button disabled={busy} onClick={onClose}>{t('取消','Cancel')}</button><button form="document-upload" type="submit" className="wb-primary" disabled={busy||!space}>{busy?t('处理中…','Saving…'):remote?t('关联','Link'):t('上传','Upload')}</button></>}>
 {error&&<p role="alert" className="non1-error">{error}</p>}
 <form id="document-upload" className="non1-form" onChange={()=>setKey(crypto.randomUUID())} onSubmit={e=>{e.preventDefault();if(!space||busy)return;const f=new FormData(e.currentTarget);const file=f.get('file') as File;setBusy(true);setError('');void(async()=>{try{if(remote){
  const doc=docs.find(d=>d.generation===f.get('generation'));
  if(!doc)throw Error(t('请选择已发布的资料','Choose a published document'));
  await api('/knowledge/library/link',{space_id:space.id,employee_id:employee,expected_version:space.version,idempotency_key:key,
   id:doc.id,revision:doc.revision,generation:doc.generation,...(revision?{document_id:revision.id,document_version:revision.version}:{})});
 }else{if(!file||file.size>1048576)throw Error(t('文件大小不能超过 1 MiB','Maximum file size is 1 MiB'));const bytes=new Uint8Array(await file.arrayBuffer());let raw='';for(let i=0;i<bytes.length;i+=8192)raw+=String.fromCharCode(...bytes.subarray(i,i+8192));await api('/knowledge/uploads',{name:file.name,space_id:space.id,employee_id:revision?.employee_id||f.get('employee_id'),expected_version:space.version,idempotency_key:key,content_base64:btoa(raw),media_type:file.type||'application/octet-stream',...(revision?{document_id:revision.id,document_version:revision.version}:{})});}await onSaved();onClose();}catch(e){setError(e instanceof Error?e.message:'SERVICE_UNAVAILABLE');}finally{setBusy(false);}})();}}>
 <fieldset disabled={busy}>
 {!revision&&<label>{t('资料来源','Source')}<select value={remote?'library':'local'} onChange={e=>setRemote(e.target.value==='library')}>
 <option value="local">{t('本地文件','Local file')}</option><option value="library">{t('知识中台','Knowledge platform')}</option></select></label>}
 {!remote&&<label>{t('文件','File')}<input name="file" type="file" required/><small>{t('最大 1 MiB','Up to 1 MiB')}</small></label>}<label>{t('工作空间','Workspace')}<select required disabled={!!revision} defaultValue={revision?.space.id||""} onChange={e=>void choose(e.target.value)}><option value="">{t('选择空间','Choose workspace')}</option>{spaces.filter(s=>s.can_manage).map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label><label>{t('使用该资料的员工','Employee using this document')}<select key={space?.id||''} name="employee_id" onChange={e=>setEmployee(e.target.value)} required disabled={!!revision} defaultValue={revision?.employee_id||""}><option value="">{t('选择员工','Choose employee')}</option>{employees.filter(e=>e.assignment.department_id===space?.department_id).map(e=><option key={e.id} value={e.id}>{e.definition.name}</option>)}</select></label> {remote&&<label>{t('已发布资料','Published document')}<select required key={employee} name="generation" defaultValue="">
 <option value="">{t('请选择资料','Choose document')}</option>
 {docs.map(d=><option key={d.generation} value={d.generation}>{d.collection} · {d.name} · v{d.revision}</option>)}
 </select></label>}
 </fieldset>
 </form></Drawer>;
}
