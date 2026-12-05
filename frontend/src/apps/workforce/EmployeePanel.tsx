import PageActions from './PageActions';
import EmptyState from '../../components/EmptyState';
import { useState } from 'react';
import Drawer from '../../components/Drawer';
import {type Job, type JobTemplate} from './JobCatalog';
export type EmployeeDraft={job_id?:string|null;id:string;key:string;name:string;role:string;responsibilities:string;department_id:string|null;expected_outputs:string[];prerequisites:string[];version:number;state:string;deleted_at?:string|null};
export type Employee={can_manage?:boolean;source_template?:{id:string;version:number};id:string;state:string;version:number;draft:number;active:number|null;assignment:{department_id:string;owner_id:string};definition:{job_id?:string|null;name:string;role:string;responsibilities:string;bindings:Record<string,{profile_id:string}>}};
type Department={can_manage?:boolean;id:string;name:string;active:number};
type Template=JobTemplate;
type Props={jobs:Job[];manageCatalog:boolean;employees:Employee[];drafts:EmployeeDraft[];departments:Department[];templates:Template[];accounts:string[];admin:boolean;en:boolean;api:<T>(path:string,body?:unknown,method?:string)=>Promise<T>;refresh:()=>Promise<void>;onHistory:(e:Employee)=>void;onRun:(e:Employee,kind:'trial'|'submit')=>void};
export default function EmployeePanel(p:Props){
 const t=(a:string,b:string)=>p.en?b:a;
 const [jobId,setJobId]=useState('');
 const [viewDraft,setViewDraft]=useState<EmployeeDraft|null>(null);
 const jobName=(id?:string|null)=>p.jobs.find(j=>j.id===id)?.name||t('未指定岗位','Unassigned job');
 const [form,setForm]=useState<'draft'|'edit'|'bind'|'batch'|'delete'|'trial'|'submit'|null>(null);
 const [target,setTarget]=useState<Employee|EmployeeDraft|null>(null);
 const [batchAccounts,setBatchAccounts]=useState<string[]|null>(null);
 const [key,setKey]=useState('');const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [notice,setNotice]=useState('');
 const [selected,setSelected]=useState<string[]>([]);const [trash,setTrash]=useState(false);
 const [inputs,setInputs]=useState<{id:string;name?:string}[]>([]);
 const name=(e:Employee|EmployeeDraft)=>'definition' in e?e.definition.name:e.name;
 const states:Record<string,string>={preparing:t('待配置','Preparing'),draft:t('待验证','Needs validation'),active:t('已启用','Enabled'),disabled:t('已停用','Stopped'),disabling:t('停用处理中','Stopping'),enabling:t('启用处理中','Enabling'),deleted:t('已删除','Deleted')};
 const messages:Record<string,string>={DISABLE_BEFORE_DELETE:t('请先停用员工，确认执行授权已撤销后再删除。','Stop the employee before deletion.'),SUCCESSFUL_TRIAL_REQUIRED:t('请先完成当前配置的试运行。','Complete a trial of the current configuration first.'),EMPLOYEE_VERSION_CONFLICT:t('配置已变化，请刷新后重试。','Configuration changed. Refresh and retry.'),IDEMPOTENCY_CONFLICT:t('此请求已经提交，请关闭窗口后重新发起修改后的请求。','This request was already submitted. Reopen the dialog for a changed request.')};
 const textError=(e:unknown)=>{const s=e instanceof Error?e.message:String(e);return messages[s]||s;};
 function open(f:typeof form,e:Employee|EmployeeDraft|null=null){setJobId(e?('definition' in e?e.definition.job_id:e.job_id)||'':'');setBatchAccounts(null);setTarget(e);setForm(f);setKey(crypto.randomUUID());setError('');setNotice('');}
 async function act(fn:()=>Promise<void>){setBusy(true);setError('');try{await fn();await p.refresh();}catch(e){setError(textError(e));}finally{setBusy(false);}}
 const chosen=p.employees.filter(e=>selected.includes(e.id)&&e.state!=='deleted'&&e.can_manage!==false);
 async function lifecycle(action:'publish'|'disable'|'enable'|'restore',items:Employee[]){await act(async()=>{const results=[];for(const e of items){try{await p.api(`/employees/${e.id}/${action}`,{expected_version:e.version});results.push(`${name(e)}: ${t('完成','Done')}`);}catch(err){results.push(`${name(e)}: ${textError(err)}`);}}setNotice(results.join('\n'));});}
 async function openRuns(kind:'trial'|'submit'){await act(async()=>{if(!chosen.length)return;setInputs(await p.api(`/employees/${chosen[0].id}/inputs`));open(kind);});}
 async function save(ev:React.FormEvent<HTMLFormElement>){ev.preventDefault();const f=new FormData(ev.currentTarget);const values=Object.fromEntries(f);const job=p.jobs.find(j=>j.id===jobId);const oldRole=target?('definition' in target?target.definition.role:target.role):'';const role=job?.name||oldRole||String(values.name||'');const template=p.templates.find(x=>x.id===values.template);await act(async()=>{
  if(form==='draft'){
   const d=target&&!('definition' in target)?target:null;
   await p.api('/employee-drafts',{key:d?.key||key,expected_version:d?.version||0,name:values.name,job_id:jobId||null,role,responsibilities:values.responsibilities,department_id:values.department_id||null,expected_outputs:String(values.expected_outputs||'').split('\n').filter(Boolean),prerequisites:String(values.prerequisites||'').split('\n').filter(Boolean)});
  }else if(form==='edit'&&target){await p.api(`/employees/${target.id}`,{...values,job_id:jobId||null,role,expected_version:target.version},'PUT');}
  else if(form==='bind'&&target&&!('definition' in target)){await p.api('/employees',{key:target.key,draft_version:target.version,name:target.name,...values,job_id:jobId||null,template_version:template?.version});}
  else if(form==='batch'){
   const count=Number(values.count);if(!batchAccounts&&count>p.accounts.length)throw Error(t(`需要 ${count} 个独立执行身份，目前可用 ${p.accounts.length} 个。`,`Requires ${count} independent identities; ${p.accounts.length} available.`));
   const accounts=batchAccounts||p.accounts.slice(0,count);setBatchAccounts(accounts);
   const result=await p.api<{items:{index:number;ok:boolean;error?:string}[]}>('/employee-batches',{key,name:values.name,department_id:values.department_id,template:values.template,template_version:template?.version,job_id:jobId||null,accounts});
   setNotice(result.items.map(x=>`${values.name} ${x.index}: ${x.ok?t('已创建，待验证','Created, needs validation'):x.error}`).join('\n'));
   if(result.items.some(x=>!x.ok)){await p.refresh();throw Error(t('部分创建失败。结果已保留，请处理失败项后重试相同请求。','Some items failed. Outcomes were retained; retry the same request after resolving them.'));}
  }else if(form==='delete'&&target){await p.api(`/${'definition' in target?'employees':'employee-drafts'}/${target.id}`,{expected_version:target.version},'DELETE');setSelected(s=>s.filter(id=>id!==target.id));}
  else if(form==='trial'||form==='submit'){
   const results=[];for(const e of chosen){try{const r=await p.api<{run_id:string}>(`/employees/${e.id}/${form}`,{...values,key});results.push(`${name(e)}: ${r.run_id}`);}catch(err){results.push(`${name(e)}: ${textError(err)}`);}}setNotice(results.join('\n'));
  }
  setForm(null);setTarget(null);
 });}
 async function copy(e:Employee|EmployeeDraft){await act(async()=>{
  const source='definition' in e?e.definition:e;
  await p.api('/employee-drafts',{key:crypto.randomUUID(),name:`${source.name} ${t('副本','copy')}`,job_id:source.job_id||null,role:source.role,responsibilities:source.responsibilities,department_id:'definition' in e?e.assignment.department_id:e.department_id,expected_outputs:'definition' in e?[]:e.expected_outputs,prerequisites:'definition' in e?[]:e.prerequisites});
 });}
 const draftTarget=target&&!('definition' in target)?target:null;
 const definition=target&&('definition' in target?target.definition:target);
 const departmentField=<label>{t('所属部门','Department')}<select name="department_id" defaultValue={draftTarget?.department_id||''} required={form!=='draft'}><option value="">{t('选择部门','Choose department')}</option>{p.departments.filter(d=>d.active&&d.can_manage!==false).map(d=><option value={d.id} key={d.id}>{d.name}</option>)}</select></label>;
 return <>
 {error&&!form&&<div role="alert" className="non1-error">{error}</div>}
 <PageActions><button onClick={()=>setTrash(!trash)}>{trash?t('返回员工','Back to employees'):t('回收站','Recycle bin')}</button>{p.admin&&<><button onClick={()=>open('batch')}>{t('按模板批量创建','Create from template')}</button><button className="wb-primary" onClick={()=>open('draft')}>{t('新建数字员工','New employee')}</button></>}</PageActions>
 {!p.drafts.some(d=>(d.state==='deleted')===trash)&&!p.employees.some(e=>(e.state==='deleted')===trash)&&<EmptyState title={trash?t('回收站为空','Recycle bin is empty'):t('暂无数字员工','No digital employees')} description={trash?t('删除的员工将在这里保留，便于恢复和查看历史。','Deleted employees appear here for recovery and history.'):p.admin?t('选择“新建数字员工”建立档案，或按模板批量创建。','Create a digital employee profile or create employees from a template.'):t('获准范围内的数字员工将在这里显示。','Digital employees in your authorized scope will appear here.')}/>}
 {notice&&<pre className="employee-outcomes" role="status">{notice}</pre>}
 {!trash&&p.admin&&chosen.length>0&&<div className="non1-actions"><span>{t('已选择','Selected')} {chosen.length}</span><button disabled={busy} onClick={()=>void openRuns('trial')}>{t('批量试运行','Trial selected')}</button><button disabled={busy} onClick={()=>void lifecycle('publish',chosen)}>{t('批量启用','Enable selected')}</button><button disabled={busy} onClick={()=>void openRuns('submit')}>{t('批量派工','Assign work')}</button><button disabled={busy} onClick={()=>void lifecycle('disable',chosen)}>{t('批量停用','Stop selected')}</button></div>}
 <div className="non1-grid employee-grid">{p.drafts.filter(d=>(d.state==='deleted')===trash).map(d=><article className="wb-card" key={d.id}><h2>{d.name}</h2><span className="wb-badge">{states[d.state]}</span><p>{t('岗位：','Job: ')}{jobName(d.job_id)}</p><p className="employee-summary">{d.responsibilities}</p><button aria-haspopup="dialog" onClick={()=>setViewDraft(d)}>{t('职责与启用准备','Duties and setup requirements')}</button>{p.admin&&(d.department_id===null?p.manageCatalog:p.departments.some(x=>x.id===d.department_id&&x.can_manage!==false))&&<div className="non1-actions">{trash?<button disabled={busy} onClick={()=>void act(async()=>{await p.api(`/employee-drafts/${d.id}/restore`,{expected_version:d.version});})}>{t('恢复','Restore')}</button>:<><button onClick={()=>open('draft',d)}>{t('编辑','Edit')}</button><button disabled={busy} onClick={()=>void copy(d)}>{t('复制','Copy')}</button><button onClick={()=>open('bind',d)}>{t('配置执行能力','Configure execution')}</button><button onClick={()=>open('delete',d)}>{t('删除','Delete')}</button></>}</div>}</article>)}</div>
 <div className="non1-grid employee-grid">{p.employees.filter(e=>(e.state==='deleted')===trash).map(e=><article className="wb-card" key={e.id}>
 {!trash&&p.admin&&e.can_manage!==false&&<label><input type="checkbox" checked={selected.includes(e.id)} onChange={ev=>setSelected(s=>ev.target.checked?[...s,e.id]:s.filter(id=>id!==e.id))}/>{t('选择','Select')}</label>}
 <h2>{e.definition.name}</h2><span className="wb-badge">{states[e.state]||e.state}</span><p>{t('岗位：','Job: ')}{jobName(e.definition.job_id)} · {p.departments.find(d=>d.id===e.assignment.department_id)?.name}</p><p>{e.definition.responsibilities}</p>{e.source_template&&<p className="wb-muted">{t('创建模板：','Created from: ')}{e.source_template.id} · v{e.source_template.version}</p>}<small>{t('配置版本','Configuration')} {e.draft} · {t('启用版本','Enabled revision')} {e.active||'—'}</small>
 <div className="non1-actions">{p.admin&&e.can_manage!==false&&(trash?<button disabled={busy} onClick={()=>void lifecycle('restore',[e])}>{t('恢复','Restore')}</button>:<>
 <button disabled={busy||['disabling','enabling'].includes(e.state)} onClick={()=>open('edit',e)}>{t('编辑','Edit')}</button><button disabled={busy} onClick={()=>void copy(e)}>{t('复制','Copy')}</button>
 {['draft','active'].includes(e.state)&&<><button onClick={()=>p.onRun(e,'trial')}>{t('试运行','Trial')}</button><button disabled={busy||e.active===e.draft} onClick={()=>void lifecycle('publish',[e])}>{t('启用','Enable')}</button>{e.state==='active'&&<button onClick={()=>p.onRun(e,'submit')}>{t('派工','Assign work')}</button>}</>}
 {['disabled','enabling'].includes(e.state)&&<button disabled={busy} onClick={()=>void lifecycle('enable',[e])}>{t('重新配置启用','Prepare reactivation')}</button>}
 {e.state!=='disabled'&&<button disabled={busy} onClick={()=>void lifecycle('disable',[e])}>{t('停用','Stop')}</button>}
 <button onClick={()=>open('delete',e)}>{t('删除','Delete')}</button></>)}<button onClick={()=>p.onHistory(e)}>{t('历史与成果','History & results')}</button></div>
 </article>)}</div>
 {viewDraft&&<Drawer title={viewDraft.name} closeLabel={t('关闭','Close')} onClose={()=>setViewDraft(null)} footer={<button onClick={()=>setViewDraft(null)}>{t('关闭','Close')}</button>}>
 <section className="employee-profile"><h3>{t('工作职责','Responsibilities')}</h3><p>{viewDraft.responsibilities}</p>{viewDraft.expected_outputs.length>0&&<><h3>{t('交付成果','Expected outputs')}</h3><ul>{viewDraft.expected_outputs.map((x,i)=><li key={i}>{x}</li>)}</ul></>}{viewDraft.prerequisites.length>0&&<><h3>{t('启用前准备','Prerequisites')}</h3><ul>{viewDraft.prerequisites.map((x,i)=><li key={i}>{x}</li>)}</ul></>}</section>
 </Drawer>}
 {form&&<Drawer title={form==='delete'?t('删除数字员工','Delete employee'):form==='batch'?t('按模板批量创建','Create from template'):form==='bind'?t('配置执行能力','Configure execution'):form==='trial'||form==='submit'?t('批量派发','Dispatch selected'):target?t('编辑数字员工','Edit employee'):t('新建数字员工','New employee')} busy={busy} closeLabel={t('关闭','Close')} onClose={()=>setForm(null)} footer={<><button disabled={busy} onClick={()=>setForm(null)}>{t('取消','Cancel')}</button><button form="employee-editor" type="submit" className="wb-primary" disabled={busy}>{busy?t('处理中…','Working…'):t('确认','Confirm')}</button></>}>
 {error&&<div role="alert" className="non1-error">{error}</div>}
 <form id="employee-editor" className="non1-form" onSubmit={save}><fieldset disabled={busy}>
 {form==='delete'?<><p>{target&&name(target)}</p><p>{t('删除后移入回收站，保留历史工作与成果；恢复后不会自动启用。已配置执行能力的员工需要先停用。','Deletion retains history and results. Restoring does not enable execution. Stop configured employees first.')}</p></>:form==='trial'||form==='submit'?<><p>{t('分别为所选员工创建独立任务和会话。','Each selected employee receives an independent task and session.')}</p><label>{t('工作类型','Work type')}<select name="work_type">{Object.keys(chosen[0]?.definition.bindings||{}).map(k=><option key={k}>{k}</option>)}</select></label><label>{t('登记输入','Registered input')}<select name="sample" required>{inputs.map(i=><option key={i.id} value={i.id}>{i.name||i.id}</option>)}</select></label><label>{t('工作目标','Goal')}<textarea name="goal" required maxLength={4000}/></label></>:<>
 {form!=='bind'&&<label>{t('名称','Name')}<input name="name" required maxLength={form==='batch'?100:120} defaultValue={definition?.name}/></label>}
 <label>{t('任职岗位','Job')}<select value={jobId} onChange={ev=>setJobId(ev.target.value)}><option value="">{t('暂不指定','Unassigned')}</option>{p.jobs.filter(j=>j.active||j.id===jobId).map(j=><option key={j.id} value={j.id}>{j.name}{j.active?'':t('（已停用）',' (retired)')}</option>)}</select></label>
 {(form==='draft'||form==='edit')&&<><label>{t('工作职责','Responsibilities')}<textarea name="responsibilities" required maxLength={2000} defaultValue={definition?.responsibilities}/></label></>}
 {form!=='edit'&&departmentField}
 {form==='draft'&&<><label>{t('交付成果（每行一项）','Outputs (one per line)')}<textarea name="expected_outputs" defaultValue={draftTarget?.expected_outputs.join('\n')}/></label><label>{t('准备事项（每行一项）','Prerequisites (one per line)')}<textarea name="prerequisites" defaultValue={draftTarget?.prerequisites.join('\n')}/></label></>}
 {(form==='bind'||form==='batch')&&<><label>{t('岗位模板','Job template')}<select name="template" required><option value="">{t('选择模板','Choose template')}</option>{p.templates.filter(x=>!x.job_id||x.job_id===jobId).map(x=><option key={x.id} value={x.id}>{x.name} · {x.version.slice(0,8)}</option>)}</select></label>{!p.templates.length&&<p>{t('尚未配置可执行岗位模板。','No executable job templates configured.')}</p>}</>}
 {form==='bind'&&<label>{t('独立执行身份','Execution identity')}<select name="account" required><option value="">{t('选择身份','Choose identity')}</option>{p.accounts.map(a=><option key={a}>{a}</option>)}</select></label>}
 {form==='batch'&&<><label>{t('创建数量','Number of employees')}<input name="count" type="number" min={1} max={20} defaultValue={5} required/></label><p>{t('可用独立执行身份：','Available independent identities: ')}{p.accounts.length}</p><p>{t('每名员工保留独立身份、会话和工作历史。创建后可选中全部员工，统一试运行、启用和派工。','Each employee has independent identity, sessions and work history. Select them together for trials, activation and work.')}</p></>}
 {form==='edit'&&<p>{t('修改保存为新配置版本；当前启用版本继续服务，新版本通过试运行后发布。','Edits create a new revision. The enabled revision continues serving until the new revision passes a trial and is published.')}</p>}
 </>}
 </fieldset></form></Drawer>}
 </>;
}
