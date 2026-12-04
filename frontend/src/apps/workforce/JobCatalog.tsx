import PageActions from './PageActions';
import EmptyState from '../../components/EmptyState';
import {useState} from 'react';
import Drawer from '../../components/Drawer';
export type Job={id:string;name:string;responsibilities:string;requirements:string;active:number;version:number};
export type JobTemplate={id:string;revision?:number;name:string;role:string;responsibilities:string;job_id:string|null;version:string;classification_version:number;capability_refs:string[];knowledge_refs:string[];work_types:string[]};
type Props={jobs:Job[];manage:boolean;en:boolean;api:<T>(path:string,body?:unknown,method?:string)=>Promise<T>;refresh:()=>Promise<void>};
export default function JobCatalog(p:Props){
 const t=(zh:string,en:string)=>p.en?en:zh;
 const [edit,setEdit]=useState<Job|'new'|null>(null);const [busy,setBusy]=useState(false);const [error,setError]=useState('');
 const job=edit&&edit!=='new'&&'active' in edit?edit:null;

 async function save(e:React.FormEvent<HTMLFormElement>){e.preventDefault();const f=new FormData(e.currentTarget);setBusy(true);setError('');try{
await p.api(`/jobs${job?`/${job.id}`:''}`,{name:f.get('name'),responsibilities:f.get('responsibilities'),requirements:f.get('requirements'),active:f.get('active')!=='false',expected_version:job?.version||0},job?'PUT':'POST');
  await p.refresh();setEdit(null);
 }catch(e){setError(e instanceof Error?e.message:String(e));}finally{setBusy(false);}}
 function open(value:typeof edit){setError('');setEdit(value);}
 return <>
 <PageActions>{p.manage&&<button className="wb-primary" onClick={()=>open('new')}>{t('新建岗位','New job')}</button>}</PageActions>
 <div className="non1-grid">{p.jobs.map(j=><article className="wb-card" key={j.id}><h2>{j.name}</h2><span className="wb-badge">{j.active?t('在用','Active'):t('已停用','Retired')}</span><p>{j.responsibilities}</p>{j.requirements&&<p>{t('任职要求：','Requirements: ')}{j.requirements}</p>}<small>{t('岗位版本','Job version')} {j.version}</small>{p.manage&&<div className="non1-actions"><button onClick={()=>open(j)}>{t('编辑岗位','Edit job')}</button></div>}</article>)}</div>
 {!p.jobs.length&&<EmptyState title={t('暂无岗位','No jobs')} description={p.manage?t('选择“新建岗位”，定义共同职责与任职要求。','Choose “New job” to define shared duties and requirements.'):t('管理员建立岗位后，可在这里查看岗位职责。','Jobs created by an administrator will appear here.')}/>}
 {edit&&<Drawer title={job?t('编辑岗位','Edit job'):t('新建岗位','New job')} closeLabel={t('关闭','Close')} busy={busy} onClose={()=>setEdit(null)} footer={<><button disabled={busy} onClick={()=>setEdit(null)}>{t('取消','Cancel')}</button><button disabled={busy} form="job-editor" type="submit" className="wb-primary">{t('保存','Save')}</button></>}>
 {error&&<p role="alert" className="non1-error">{error==='JOB_VERSION_CONFLICT'||error==='TEMPLATE_VERSION_CONFLICT'?t('数据已变化，请关闭窗口并刷新后重试。','Data changed. Close this dialog and refresh before retrying.'):error}</p>}
 <form id="job-editor" className="non1-form" onSubmit={save}><fieldset disabled={busy}>{<><label>{t('岗位名称','Job title')}<input name="name" required maxLength={120} defaultValue={job?.name}/></label><label>{t('岗位职责','Responsibilities')}<textarea name="responsibilities" required maxLength={2000} defaultValue={job?.responsibilities}/></label><label>{t('任职要求','Requirements')}<textarea name="requirements" maxLength={2000} defaultValue={job?.requirements}/></label>{job&&<label>{t('状态','Status')}<select name="active" defaultValue={job.active?'true':'false'}><option value="true">{t('在用','Active')}</option><option value="false">{t('停用（保留已有员工与历史）','Retire (retain employees and history)')}</option></select></label>}</>}</fieldset></form>
 </Drawer>}
 </>;
}
