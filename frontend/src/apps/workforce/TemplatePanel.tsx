import PageActions from './PageActions';
import EmptyState from '../../components/EmptyState';
import {useState} from 'react';
import Drawer from '../../components/Drawer';
import DetailTabs from '../../components/DetailTabs';
import DefinitionView from './DefinitionView';
import {changedFields,parseRequirements,referenceLines,type TemplateDefinition} from './templateModel';
import type {Job,JobTemplate} from './JobCatalog';
type Revision={revision:number;definition:TemplateDefinition;fingerprint:string;actor:string;recorded_at:number;source:string};
type Detail={id:string;version:string;revision:number;definition:TemplateDefinition;revisions:Revision[]};
type Props={jobs:Job[];templates:JobTemplate[];manage:boolean;en:boolean;api:<T>(path:string,body?:unknown,method?:string)=>Promise<T>;refresh:()=>Promise<void>};
type Row={key:string;kind:string;profile_id:string;profile_digest:string;requires:string};
const blank:TemplateDefinition={name:'',role:'',responsibilities:'',audience:'',owner:null,job_id:null,capability_refs:[],knowledge_refs:[],bindings:{}};
export default function TemplatePanel(p:Props){
 const t=(zh:string,en:string)=>p.en?en:zh;
 const [detail,setDetail]=useState<Detail|null>(null);const [creating,setCreating]=useState(false);const [tab,setTab]=useState('config');const [revision,setRevision]=useState(0);
 const [rows,setRows]=useState<Row[]>([]);const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [dirty,setDirty]=useState(false);
 const labels:Record<string,string>={name:t('名称','Name'),role:t('职责类别','Role description'),responsibilities:t('职责','Responsibilities'),audience:t('服务对象','Audience'),job_id:t('适用岗位','Job'),capability_refs:t('能力引用','Capabilities'),knowledge_refs:t('知识引用','Knowledge'),bindings:t('工作类型与执行配置','Work types and profiles'),owner:t('既有联系人描述','Legacy contact')};
 const errors:Record<string,string>={TEMPLATE_VERSION_CONFLICT:t('模板已变化，请关闭并重新打开后再编辑。','The template changed. Close and reopen before editing.'),INVALID_REQUIREMENTS:t('接口要求每行填写“接口名称 版本范围”，名称不能重复。','Use one interface name and version range per line, without duplicate names.'),INVALID_BINDINGS:t('请配置 1–16 个不同的工作类型。','Configure 1–16 distinct work types.'),INVALID_PROFILE_DIGEST:t('执行配置指纹需要 64 位十六进制值。','A profile digest must contain 64 hexadecimal characters.')};
 function show(d:Detail,newItem=false){setDetail(d);setCreating(newItem);setTab('config');setRevision(d.revisions[0]?.revision||0);setDirty(false);setRows(Object.entries(d.definition.bindings).map(([kind,b])=>({key:crypto.randomUUID(),kind,...b,requires:Object.entries(b.requires).map(([k,v])=>`${k} ${v}`).join('\n')})));}
 async function open(id:string){setBusy(true);setError('');try{show(await p.api<Detail>(`/job-templates/${encodeURIComponent(id)}`));}catch(e){setError(String(e instanceof Error?e.message:e));}finally{setBusy(false);}}
 function close(){if(busy)return;if(dirty&&!window.confirm(t('放弃尚未保存的修改？','Discard unsaved changes?')))return;setDetail(null);setError('');}
 async function save(e:React.FormEvent<HTMLFormElement>){e.preventDefault();if(!detail)return;setBusy(true);setError('');try{
  const f=new FormData(e.currentTarget);const bindings:TemplateDefinition['bindings']={};
  if(!rows.length||rows.length>16)throw Error('INVALID_BINDINGS');
  for(const row of rows){if(!row.kind.trim()||Object.hasOwn(bindings,row.kind.trim()))throw Error('INVALID_BINDINGS');bindings[row.kind.trim()]={profile_id:row.profile_id.trim(),profile_digest:row.profile_digest.trim(),requires:parseRequirements(row.requires)};}
  const definition:TemplateDefinition={...detail.definition,name:String(f.get('name')),role:String(f.get('role')),responsibilities:String(f.get('responsibilities')),audience:String(f.get('audience')),job_id:String(f.get('job_id')||'')||null,capability_refs:referenceLines(String(f.get('capability_refs')||'')),knowledge_refs:referenceLines(String(f.get('knowledge_refs')||'')),bindings};
  const value=await p.api<Detail>(creating?'/job-templates':`/job-templates/${encodeURIComponent(detail.id)}`,{...(creating?{id:detail.id}:{}),definition,expected_version:creating?null:detail.version},creating?'POST':'PUT');
  const history=await p.api<Detail>(`/job-templates/${encodeURIComponent(value.id)}`);await p.refresh();show(history);setTab('history');
 }catch(e){const code=e instanceof Error?e.message:String(e);setError(errors[code]||code);}finally{setBusy(false);}}
 const selected=detail?.revisions.find(r=>r.revision===revision);const previous=detail?.revisions.find(r=>r.revision===revision-1);
 return <>
 <PageActions>{p.manage&&<button className="wb-primary" onClick={()=>{setError('');show({id:'template-'+crypto.randomUUID(),version:'',revision:0,definition:{...blank},revisions:[]},true);}}>{t('新建岗位模板','New job template')}</button>}</PageActions>
 {error&&!detail&&<p role="alert" className="non1-error">{error}</p>}
 <div className="non1-grid">{p.templates.map(x=><article className="wb-card" key={x.id}><h2>{x.name}</h2><p>{p.jobs.find(j=>j.id===x.job_id)?.name||t('未分类','Unclassified')}</p><p>{x.responsibilities}</p><p>{t('工作类型：','Work types: ')}{x.work_types.join(' · ')}</p><small>{x.revision?`v${x.revision}`:t('部署配置','Deployment configuration')}</small><div className="non1-actions"><button disabled={busy} onClick={()=>void open(x.id)}>{p.manage?t('配置与历史','Configuration & history'):t('查看配置与历史','View configuration & history')}</button></div></article>)}</div>
 {!p.templates.length&&<EmptyState title={t('暂无岗位模板','No job templates')} description={p.manage?t('选择“新建岗位模板”，配置岗位职责、服务对象和执行能力。','Choose “New job template” to configure duties, audience and execution capabilities.'):t('管理员创建模板后，可在这里查看配置与历史。','Templates created by an administrator will appear here with their configuration and history.')}/>}
 {detail&&<Drawer title={creating?t('新建岗位模板','New job template'):detail.definition.name} onClose={close} closeLabel={t('关闭','Close')} busy={busy} footer={<><button disabled={busy} onClick={close}>{t('关闭','Close')}</button>{p.manage&&tab==='config'&&<button className="wb-primary" form="template-editor" type="submit" disabled={busy}>{t('保存新版本','Save new version')}</button>}</>}>
 {error&&<p role="alert" className="non1-error">{error}</p>}
 <DetailTabs label={t('模板详情','Template details')} tabs={[{id:'config',label:t('配置','Configuration')},...(!creating?[{id:'history',label:t('版本历史','Version history')}]:[])]} value={tab} onChange={next=>{if(dirty){if(!window.confirm(t('放弃尚未保存的修改？','Discard unsaved changes?')))return;show(detail,creating);}setTab(next);}}>
 {tab==='config'?p.manage?<form key={detail.version||detail.id} id="template-editor" className="non1-form" onSubmit={save} onChange={()=>setDirty(true)}><fieldset disabled={busy}>
 <label>{t('模板名称','Template name')}<input name="name" required maxLength={120} defaultValue={detail.definition.name}/></label>
 <label>{t('适用岗位','Applicable job')}<select name="job_id" defaultValue={detail.definition.job_id||''}><option value="">{t('未分类','Unclassified')}</option>{p.jobs.filter(j=>j.active||j.id===detail.definition.job_id).map(j=><option key={j.id} value={j.id}>{j.name}</option>)}</select></label>
 <label>{t('职责类别','Role description')}<input name="role" required maxLength={200} defaultValue={detail.definition.role}/></label>
 <label>{t('岗位职责','Responsibilities')}<textarea name="responsibilities" required maxLength={2000} defaultValue={detail.definition.responsibilities}/></label>
 <label>{t('服务对象','Audience')}<textarea name="audience" required maxLength={2000} defaultValue={detail.definition.audience}/></label>
 <label>{t('能力引用（每行一项）','Capability references (one per line)')}<textarea name="capability_refs" defaultValue={detail.definition.capability_refs.join('\n')}/></label>
 <label>{t('知识引用（每行一项）','Knowledge references (one per line)')}<textarea name="knowledge_refs" defaultValue={detail.definition.knowledge_refs.join('\n')}/></label>
 <h3>{t('工作类型与执行配置','Work types and execution profiles')}</h3>
 <p className="wb-muted">{t('引用已在 DiOS 登记的执行配置和指纹；填写引用不会授予执行权限，员工仍需试运行验证。','Reference profiles and digests registered in DiOS. References do not grant permissions; each employee still requires trial validation.')}</p>
 {rows.map((row,i)=><section className="binding-card" key={row.key}><h4>{t('工作类型','Work type')} {i+1}</h4>{(['kind','profile_id','profile_digest','requires'] as const).map(field=><label key={field}>{field==='kind'?t('类型标识','Type identifier'):field==='profile_id'?t('执行配置 ID','Profile ID'):field==='profile_digest'?t('执行配置指纹','Profile digest'):t('所需接口（每行：名称 版本范围）','Required interfaces (name and version range per line)')}{field==='requires'?<textarea value={row[field]} onChange={e=>setRows(rs=>rs.map(r=>r.key===row.key?{...r,[field]:e.target.value}:r))}/>:<input required maxLength={field==='profile_digest'?64:160} pattern={field==='profile_digest'?'[0-9a-f]{64}':undefined} value={row[field]} onChange={e=>setRows(rs=>rs.map(r=>r.key===row.key?{...r,[field]:e.target.value}:r))}/>}</label>)}<button type="button" onClick={()=>{setDirty(true);setRows(rs=>rs.filter(r=>r.key!==row.key));}}>{t('移除工作类型','Remove work type')}</button></section>)}
 <button type="button" disabled={rows.length>=16} onClick={()=>{setDirty(true);setRows(rs=>[...rs,{key:crypto.randomUUID(),kind:'',profile_id:'',profile_digest:'',requires:'e2ag-work >=1,<2'}]);}}>{t('添加工作类型','Add work type')}</button>
 </fieldset></form>:<DefinitionView value={detail.definition} en={p.en}/>:<>{detail.revisions.length?<><label className="history-picker">{t('选择版本','Choose version')}<select value={revision} onChange={e=>setRevision(Number(e.target.value))}>{detail.revisions.map(r=><option key={r.revision} value={r.revision}>v{r.revision}{r.revision===detail.revision?t(' · 当前',' · Current'):''}</option>)}</select></label>{selected&&<><p>{t('记录时间：','Recorded: ')}{new Date(selected.recorded_at*1000).toLocaleString()} · {selected.actor}</p><p>{selected.source==='imported'?t('首次编辑时保留的部署配置快照。','Deployment configuration preserved at the first edit.'):!previous?t('初始配置版本。','Initial configuration version.'):t('变更字段：','Changed fields: ')+changedFields(selected.definition,previous?.definition).map(k=>labels[k]||k).join('、')}</p><DefinitionView value={selected.definition} en={p.en}/></>}</>:<p>{t('该模板来自部署配置；首次保存时将保留原始快照，并生成新版本。','This template comes from deployment configuration. Its original snapshot will be retained when the first managed version is saved.')}</p>}</>}
 </DetailTabs></Drawer>}
 </>;
}
