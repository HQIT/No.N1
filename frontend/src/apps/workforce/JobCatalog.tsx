import {useState} from 'react';
import Drawer from '../../components/Drawer';
export type Job={id:string;name:string;responsibilities:string;requirements:string;active:number;version:number};
export type JobTemplate={id:string;name:string;role:string;responsibilities:string;job_id:string|null;version:string;classification_version:number;capability_refs:string[];knowledge_refs:string[];work_types:string[]};
type Props={jobs:Job[];templates:JobTemplate[];kind:'jobs'|'templates';manage:boolean;en:boolean;api:<T>(path:string,body?:unknown,method?:string)=>Promise<T>;refresh:()=>Promise<void>};
export default function JobCatalog(p:Props){
 const t=(zh:string,en:string)=>p.en?en:zh;
 const [edit,setEdit]=useState<Job|JobTemplate|'new'|null>(null);const [busy,setBusy]=useState(false);const [error,setError]=useState('');
 const job=edit&&edit!=='new'&&'active' in edit?edit:null;
 const template=edit&&edit!=='new'&&'classification_version' in edit?edit:null;
 async function save(e:React.FormEvent<HTMLFormElement>){e.preventDefault();const f=new FormData(e.currentTarget);setBusy(true);setError('');try{
  if(template)await p.api(`/job-templates/${encodeURIComponent(template.id)}/job`,{job_id:f.get('job_id')||null,expected_version:template.classification_version},'PUT');
  else await p.api(`/jobs${job?`/${job.id}`:''}`,{name:f.get('name'),responsibilities:f.get('responsibilities'),requirements:f.get('requirements'),active:f.get('active')!=='false',expected_version:job?.version||0},job?'PUT':'POST');
  await p.refresh();setEdit(null);
 }catch(e){setError(e instanceof Error?e.message:String(e));}finally{setBusy(false);}}
 function open(value:typeof edit){setError('');setEdit(value);}
 return <>
 <p className="wb-muted">{p.kind==='jobs'?t('岗位定义职责和任职要求，可由多名员工承担。停用后停止新增任职，已有员工保留原配置。','Jobs define responsibilities and requirements and may be held by multiple employees. Retiring a job prevents new assignments; existing configurations remain intact.'):t('岗位模板保存创建员工的默认配置。每名员工独立保存配置版本，模板变化不自动更新已有员工。','Templates provide defaults for new employees. Each employee retains independent revisions; template changes do not update existing employees.')}</p>
 {p.kind==='jobs'&&p.manage&&<button className="wb-primary" onClick={()=>open('new')}>{t('新建岗位','New job')}</button>}
 <div className="non1-grid">{p.kind==='jobs'?p.jobs.map(j=><article className="wb-card" key={j.id}><h2>{j.name}</h2><span className="wb-badge">{j.active?t('在用','Active'):t('已停用','Retired')}</span><p>{j.responsibilities}</p>{j.requirements&&<p>{t('任职要求：','Requirements: ')}{j.requirements}</p>}<small>{t('岗位版本','Job version')} {j.version}</small>{p.manage&&<div className="non1-actions"><button onClick={()=>open(j)}>{t('编辑岗位','Edit job')}</button></div>}</article>):p.templates.map(x=><article className="wb-card" key={x.id}><h2>{x.name}</h2><p>{t('适用岗位：','Job: ')}{p.jobs.find(j=>j.id===x.job_id)?.name||t('未分类','Unclassified')}</p><p>{x.responsibilities}</p><dl><dt>{t('工作类型','Work types')}</dt><dd>{x.work_types.join(' · ')}</dd><dt>{t('能力引用','Capabilities')}</dt><dd>{x.capability_refs.join(' · ')||'—'}</dd><dt>{t('知识引用','Knowledge')}</dt><dd>{x.knowledge_refs.join(' · ')||'—'}</dd></dl><small title={x.version}>{t('配置指纹','Configuration fingerprint')} {x.version.slice(0,12)}</small>{p.manage&&<div className="non1-actions"><button onClick={()=>open(x)}>{t('设置适用岗位','Set job')}</button></div>}</article>)}</div>
 {p.kind==='jobs'&&!p.jobs.length&&<p>{t('暂无岗位。建立岗位后，可为员工选择任职岗位。','No jobs yet. Create a job to assign it to employees.')}</p>}
 {p.kind==='templates'&&<p className="wb-muted">{t('可执行模板由平台管理员维护。','Executable templates are maintained by platform administrators.')}</p>}
 {p.kind==='templates'&&!p.templates.length&&<p>{t('暂无可执行岗位模板。','No executable job templates configured.')}</p>}
 {edit&&<Drawer title={template?t('设置模板适用岗位','Set template job'):job?t('编辑岗位','Edit job'):t('新建岗位','New job')} closeLabel={t('关闭','Close')} busy={busy} onClose={()=>setEdit(null)} footer={<><button disabled={busy} onClick={()=>setEdit(null)}>{t('取消','Cancel')}</button><button disabled={busy} form="job-editor" type="submit" className="wb-primary">{t('保存','Save')}</button></>}>
 {error&&<p role="alert" className="non1-error">{error==='JOB_VERSION_CONFLICT'||error==='TEMPLATE_VERSION_CONFLICT'?t('数据已变化，请关闭窗口并刷新后重试。','Data changed. Close this dialog and refresh before retrying.'):error}</p>}
 <form id="job-editor" className="non1-form" onSubmit={save}><fieldset disabled={busy}>{template?<label>{t('适用岗位','Job')}<select name="job_id" defaultValue={template.job_id||''}><option value="">{t('未分类','Unclassified')}</option>{p.jobs.filter(j=>j.active||j.id===template.job_id).map(j=><option key={j.id} value={j.id}>{j.name}</option>)}</select></label>:<><label>{t('岗位名称','Job title')}<input name="name" required maxLength={120} defaultValue={job?.name}/></label><label>{t('岗位职责','Responsibilities')}<textarea name="responsibilities" required maxLength={2000} defaultValue={job?.responsibilities}/></label><label>{t('任职要求','Requirements')}<textarea name="requirements" maxLength={2000} defaultValue={job?.requirements}/></label>{job&&<label>{t('状态','Status')}<select name="active" defaultValue={job.active?'true':'false'}><option value="true">{t('在用','Active')}</option><option value="false">{t('停用（保留已有员工与历史）','Retire (retain employees and history)')}</option></select></label>}</>}</fieldset></form>
 </Drawer>}
 </>;
}
