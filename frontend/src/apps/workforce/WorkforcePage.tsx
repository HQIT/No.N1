import { useCallback, useEffect, useState } from "react";
import Drawer from "../../components/Drawer";
import PreferencesControls from "../../components/PreferencesControls";
import { usePreferences } from "../../lib/preferences";
import "../workbench/workbench.css";
import "./workforce.css";
import { sections } from "./routes";
import OrganizationPanel from "./OrganizationPanel";
import { descendants, departmentPath } from "./organizationModel";

type Department = {deleted_at?:string|null;id:string; name:string; parent_id:string|null; leader_id:string|null; active:number; version:number};
type Member = {deleted_at?:string|null;id:string; name:string; department_id:string; active:number; version:number};
type Employee = {id:string; state:string; version:number; draft:number; active:number|null; assignment:{department_id:string;owner_id:string}; definition:{name:string;role:string;responsibilities:string;bindings:Record<string,{profile_id:string}>}};
type Work = {key:string;employee:string;revision:number;kind:string;run_id:string|null;goal:string;state:string;observed_at:number|null};
type State = {access:{department_ids:string[]|null;manage_hierarchy:boolean};deleted_departments?:Department[];deleted_members?:Member[];work:Work[];work_total:number;organization:string;organization_root:{id:string;name:string;version:number}|null; actor:string; role:string; departments:Department[]; members:Member[]; employees:Employee[]; templates:{id:string;name:string;role:string}[]; accounts:string[]};
type RunView = {verified_result?:{summary?:string;evidence?:unknown[]};id:string;state:string;artifacts:{id:string;kind:string;digest:string}[];attempts:{id:string;process_id:number;session_id:string;state:string}[];[key:string]:unknown};
type History = {requests:{key:string;kind:string;run_id:string|null;observation:string|null;observed_at:number|null}[]};
const status:Record<string,[string,string]> = {draft:["草稿","Draft"],active:["已启用","Active"],disabling:["停用对账中","Disabling"],disabled:["已停用","Disabled"],queued:["排队中","Queued"],running:["执行中","Running"],succeeded:["已完成","Succeeded"],failed:["失败","Failed"],cancelled:["已取消","Cancelled"],unconfirmed:["待查询","Not observed"]};
const errors:Record<string,string> = {ORGANIZATION_SETUP_REQUIRED:"请先完成企业初始化。",DEPARTMENT_DELETE_REFERENCED:"该部门仍有关联的下级部门、成员或数字员工，请先处理关联。",MEMBER_DELETE_REFERENCED:"该成员仍是部门负责人或数字员工负责人，请先调整关联。",ORGANIZATION_OBJECT_DELETED:"记录已删除，请先从回收站恢复。",ORGANIZATION_OBJECT_NOT_DELETED:"该记录已恢复，请刷新。",ORGANIZATION_OBJECT_INACTIVE:"所属部门已停用，请先启用。",DEPARTMENT_ACCESS_DENIED:"你没有该部门的访问权限",ORGANIZATION_ADMIN_REQUIRED:"部门层级由组织管理员维护",ACCOUNT_ACCESS_DENIED:"该执行身份未分配给你的管理范围",ADMIN_REQUIRED:"当前账号只有查看权限",SUCCESSFUL_TRIAL_REQUIRED:"请先完成当前版本的试运行",DEPARTMENT_CYCLE:"部门不能移到自身或其下级",DEPARTMENT_IN_USE:"请先转移子部门、成员和数字员工",OWNER_IN_USE:"请先停用该负责人管理的数字员工",LEADER_IN_USE:"请先更换部门负责人",ORGANIZATION_VERSION_CONFLICT:"数据已变化，请刷新后重试",AUTHENTICATION_REQUIRED:"请使用有效的 No.N1 管理凭据",ACCOUNT_ALREADY_ASSIGNED:"执行身份已被使用，请刷新",EMPLOYEE_NOT_ACTIVE:"员工尚未启用或已停用",RUN_NOT_LINKED:"该任务不属于此员工",ORIGIN_DENIED:"当前页面来源未获准连接管理服务"};

export default function WorkforcePage({sub,navigate=(path:string)=>{window.location.href=path;}}:{sub:string;navigate?:(path:string)=>void}) {
  const {locale}=usePreferences();
  const en=locale==="en";
  const t=(cn:string,english:string)=>en?english:cn;
  const [token,setToken]=useState(""); const [login,setLogin]=useState("");
  const [data,setData]=useState<State|null>(null);const [error,setError]=useState("");const [busy,setBusy]=useState(false);
  const [form,setForm]=useState<"organization"|"department"|"member"|"employee"|null>(null);
  const [dirty,setDirty]=useState(false);
  const [deletion,setDeletion]=useState<{kind:"departments"|"members";row:Department|Member}|null>(null);
  const [defaultParent,setDefaultParent]=useState("");const [defaultDepartment,setDefaultDepartment]=useState("");
  const [edit,setEdit]=useState<Department|Member|null>(null);
  const [creationKey,setCreationKey]=useState(()=>crypto.randomUUID());
  const [selected,setSelected]=useState<Employee|null>(null);const [action,setAction]=useState<"trial"|"submit">("trial");
  const [inputs,setInputs]=useState<{id:string;name?:string;title?:string}[]>([]);
  const [history,setHistory]=useState<History|null>(null);const [run,setRun]=useState<RunView|null>(null);
  const [runKey,setRunKey]=useState(()=>crypto.randomUUID());
  const section=sub;
  const page=sections.find(x=>x.id===section);
  const api=useCallback(async <T,>(path:string,body?:unknown,method="POST"):Promise<T>=>{
    const response=await fetch(`/api/v1${path}`,{method:body===undefined?"GET":method,headers:{Authorization:`Bearer ${token}`,"Content-Type":"application/json"},...(body===undefined?{}:{body:JSON.stringify(body)})});
    const payload=await response.json().catch(()=>({error:"SERVICE_UNAVAILABLE"}));
    if(!response.ok)throw new Error(typeof payload.error==="string"?payload.error:typeof payload.detail==="string"?payload.detail:`HTTP ${response.status}`);
    return payload;
  },[token]);
  const refresh=useCallback(async()=>setData(await api<State>("/state")),[api]);
  useEffect(()=>{if(!token)return;let live=true;api<State>("/state").then(x=>{if(live){setData(x);setError("");}}).catch(e=>{if(live)setError(e.message);});return()=>{live=false;};},[token,api]);
  async function perform(operation:()=>Promise<void>){setBusy(true);setError("");try{await operation();await refresh();}catch(e){setError(e instanceof Error?e.message:"SERVICE_UNAVAILABLE");}finally{setBusy(false);}}
  async function openEmployee(e:Employee,kind:"trial"|"submit"){await perform(async()=>{setSelected(e);setAction(kind);setRun(null);setRunKey(crypto.randomUUID());setInputs(await api(`/employees/${e.id}/inputs`));setHistory(await api(`/employees/${e.id}`));});}
  const label=(value:string)=>status[value]?.[en?1:0]||value;
  const departmentName=(id:string|null)=>data?.departments.find(x=>x.id===id)?.name||t("顶层","Root");
  const memberName=(id:string|null)=>data?.members.find(x=>x.id===id)?.name||"—";
  const admin=data?.role==="admin";
  async function save(event:React.FormEvent<HTMLFormElement>){event.preventDefault();if(busy)return;const values=Object.fromEntries(new FormData(event.currentTarget));await perform(async()=>{
    if(form==="organization")await api("/organization",{name:values.name,expected_version:data?.organization_root?.version||0},"PUT");
    else if(form==="employee")await api("/employees",{...values,key:creationKey});
    else {const collection=form==="department"?"departments":"members";const body={...values,...(form==="department"?{parent_id:values.parent_id||null,leader_id:values.leader_id||null}:{}),active:values.active!=="false",expected_version:edit?.version||0};await api(`/${collection}${edit?`/${edit.id}`:""}`,body,edit?"PUT":"POST");}
    setForm(null);setEdit(null);setDirty(false);
  });}
  const departments=data?.departments.filter(d=>d.active)||[];
  function go(path:string) {setDirty(false);setDeletion(null);setForm(null);setEdit(null);setSelected(null);setHistory(null);setInputs([]);setRun(null);navigate(path);}
  function follow(event:React.MouseEvent<HTMLAnchorElement>,path:string) {
    if(event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
    event.preventDefault();go(path);
  }
  function workList() {return <>
    <p className="wb-muted">{t("最近 100 条执行记录，共","Latest 100 execution records; total")} {data?.work_total||0} · {t("状态以标注的最近观测为准","States reflect their dated last observations")}</p>
    {!data?.work.length?<p>{t("暂无执行记录。从数字员工发起试运行或工作后，会在这里显示。","No execution records yet. Start a trial or work from a digital employee.")}</p>:data.work.map(w=><article className="wb-card non1-work" key={w.key}>
      <div><h3>{w.goal}</h3><p>{data.employees.find(e=>e.id===w.employee)?.definition.name||w.employee} · {w.kind==="trial"?t("试运行","Trial"):t("正式工作","Work")} · {label(w.state)}</p><small>{w.observed_at?`${t("最近观测","Last observation")}: ${new Date(w.observed_at*1000).toLocaleString()}`:t("尚无状态观测","No status observation")} · {w.run_id||t("提交待对账","Submission unconfirmed")}</small></div>
      <button disabled={busy} onClick={()=>void perform(async()=>{const employee=data.employees.find(e=>e.id===w.employee);if(!employee)return;go("/employees");setSelected(employee);setHistory(await api(`/employees/${employee.id}`));})}>{t("查看执行与成果","Inspect execution & results")}</button>
    </article>)}
  </>;}

  const editorTitle=form==="organization"?t("企业设置","Enterprise settings"):form==="department"?(edit?t("编辑部门","Edit department"):t("新建部门","New department")):form==="member"?(edit?t("编辑成员 / 调动","Edit person / move"):t("添加成员","Add person")):t("新建数字员工","New digital employee");
  function closeEditor(){if(busy)return;if(dirty&&!window.confirm(t("放弃尚未保存的修改？","Discard unsaved changes?")))return;setForm(null);setEdit(null);setDirty(false);setError("");}
  function openDelete(kind:"departments"|"members",row:Department|Member){setError("");setDeletion({kind,row});}
  const editor=data&&admin&&form&&<Drawer key={`${form}-${edit?.id||"new"}`} title={editorTitle} closeLabel={t("关闭","Close")} onClose={closeEditor} busy={busy}
    footer={<><button type="button" disabled={busy} onClick={closeEditor}>{t("取消","Cancel")}</button><button type="submit" form="non1-editor" className="wb-primary" disabled={busy}>{busy?t("保存中…","Saving…"):t("保存","Save")}</button></>}>
    {error&&<div role="alert" className="non1-error">{en?error:errors[error]||error}</div>}
    <form id="non1-editor" className="non1-form" onSubmit={save} onChange={()=>setDirty(true)}><fieldset disabled={busy}><label>{t("名称","Name")}<input name="name" required maxLength={120} defaultValue={form==="organization"?data.organization:edit?.name}/></label>
      {form!=="organization"&&(form==="department"?<><label>{t("上级部门","Parent department")}<select name="parent_id" defaultValue={(edit as Department)?.parent_id||defaultParent}><option value="">{t("顶层","Root")}</option>{departments.filter(x=>!edit||!descendants(data!.departments,edit.id).has(x.id)).map(d=><option key={d.id} value={d.id}>{departmentPath(data!.departments,d.id).map(x=>x.name).join(" / ")}</option>)}</select></label><label>{t("部门负责人","Department lead")}<select name="leader_id" defaultValue={(edit as Department)?.leader_id||""}><option value="">{t("暂不指定","Unassigned")}</option>{data.members.filter(x=>x.active).map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select></label></>:<label>{t("所属部门","Department")}<select name="department_id" required defaultValue={(edit as Member)?.department_id||defaultDepartment}><option value="">{t("选择部门","Choose department")}</option>{departments.map(d=><option key={d.id} value={d.id}>{departmentPath(data!.departments,d.id).map(x=>x.name).join(" / ")}</option>)}</select></label>)}
      {form==="employee"&&<><label>{t("真人负责人","Human owner")}<select name="owner_id" required><option value="">{t("选择负责人","Choose owner")}</option>{data.members.filter(x=>x.active).map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select></label><label>{t("岗位模板","Role template")}<select name="template" required>{data.templates.map(x=><option value={x.id} key={x.id}>{x.name} · {x.role}</option>)}</select></label><label>{t("独立执行身份","Dedicated execution identity")}<select name="account" required><option value="">{t("选择可用身份","Choose available identity")}</option>{data.accounts.map(x=><option key={x}>{x}</option>)}</select></label>{!data.accounts.length&&<p>{t("暂无可用执行身份，请管理员补充预置身份。","No available execution identities. Ask an administrator to provision one.")}</p>}</>}
      {edit&&<label>{t("状态","Status")}<select name="active" defaultValue={edit.active?"true":"false"}><option value="true">{t("启用","Active")}</option><option value="false">{t("停用","Inactive")}</option></select></label>}
      </fieldset></form>
  </Drawer>;
  return <div className="workbench non1-management">
    <aside className="wb-sidebar">
      <a className="wb-brand" href="/" onClick={e=>follow(e,"/")}><span className="wb-brand-mark">N+</span><span>No.N1<small>{t("数字员工服务平台","Digital workforce service platform")}</small></span></a>
      <div className="wb-org"><span className="wb-org-icon">N</span><span>{data?.organization||t("企业待初始化","Enterprise setup required")}<small>{data?.access.department_ids!==null&&data?t("已授权部门","Authorized departments"):t("组织管理范围","Organization scope")}</small></span></div>
      <nav aria-label={t("主导航","Main navigation")}>{data?.organization_root&&sections.map(item=><a key={item.id} className={section===item.id?"active":""} aria-current={section===item.id?"page":undefined} href={item.path} onClick={e=>follow(e,item.path)}>{en?item.en:item.zh}{!item.live&&<small>{t("未开放","Not available")}</small>}</a>)}</nav>
      <div className="wb-sidebar-bottom"><small>{t("由 DiOS 提供执行与治理能力","Execution and governance powered by DiOS")}</small></div>
    </aside>
    <div className="non1-body"><header className="non1-toolbar"><PreferencesControls />{data&&<span>{data.actor} · {data.role==="reader"?t("只读成员","Reader"):data.access.manage_hierarchy?t("组织管理员","Organization administrator"):t("部门管理员","Department administrator")} <button onClick={()=>{setToken("");setLogin("");setData(null);setSelected(null);setHistory(null);setRun(null);setForm(null);setEdit(null);setInputs([]);}}>{t("退出","Sign out")}</button></span>}</header>
    <main className="non1-content">
      <h1>{page?(en?page.en:page.zh):t("页面不存在","Page not found")}</h1>
      <p className="wb-muted">{!page?.live?t("此功能尚未接入服务。","This function is not connected yet."):section!=="organization"&&section!=="employees"?t("当前组织的员工与执行记录。","Employees and execution records in the current organization."):section==="organization"?t("维护部门层级、真人成员与负责人。","Manage departments, people and responsible owners."):t("从岗位模板建档，试运行后启用，保留工作与成果历史。","Create from a role template, validate a trial, then activate with retained work history.")}</p>
      {error&&!form&&!deletion&&<div role="alert" className="non1-error">{en?error:errors[error]||error}</div>}
      {!data?<form className="non1-form wb-card" onSubmit={e=>{e.preventDefault();if(login===token)void perform(refresh);else setToken(login);}}><label>{t("No.N1 管理凭据","No.N1 management credential")}<input type="password" autoComplete="off" required value={login} onChange={e=>setLogin(e.target.value)}/></label><p>{t("使用平台管理员配置的凭据；仅在本页内存中保留。","Use the credential configured by your platform administrator. Kept in page memory only.")}</p><button className="wb-primary">{t("连接管理服务","Connect")}</button></form>:!data.organization_root?<section className="wb-card"><h2>{t("初始化企业","Set up your enterprise")}</h2><p>{t("此安装仅服务一家企业。填写企业名称后，再建立部门、成员与数字员工。","This installation serves one enterprise. Set its name, then add departments, people and digital employees.")}</p>{data.access.manage_hierarchy?<form className="non1-form" onSubmit={e=>{e.preventDefault();const values=new FormData(e.currentTarget);void perform(async()=>{await api("/organization",{name:values.get("name"),expected_version:0},"PUT");});}}><fieldset disabled={busy}><label>{t("企业名称","Enterprise name")}<input name="name" required maxLength={120} autoComplete="organization"/></label><button className="wb-primary" disabled={busy}>{t("完成初始化","Complete setup")}</button></fieldset></form>:<p>{t("请联系企业管理员完成初始化。","Ask your enterprise administrator to complete setup.")}</p>}</section>:<>
      <p className="wb-muted">{data.access.department_ids===null?t("范围：整个组织","Scope: entire organization"):t("范围：","Scope: ")+ (data.departments.map(d=>d.name).join("、")||t("尚未分配部门","No departments assigned"))} · {data.role==="reader"?t("仅可查看","Read only"):data.access.manage_hierarchy?t("可管理组织、成员与数字员工","Manage organization, people and digital employees"):t("可管理范围内成员与数字员工；部门层级由组织管理员维护","Manage people and digital employees in scope; hierarchy is managed by the organization administrator")}</p>
      <div className="non1-actions"><button disabled={busy} onClick={()=>void perform(refresh)}>{t("刷新","Refresh")}</button>{data.access.manage_hierarchy&&section==="organization"&&<button disabled={busy} onClick={()=>{setDirty(false);setError("");setEdit(null);setForm("organization");}}>{t("企业设置","Enterprise settings")}</button>}{admin&&section==="employees"&&<button className="wb-primary" onClick={()=>{setDirty(false);setError("");setForm("employee");setEdit(null);setCreationKey(crypto.randomUUID());}}>{t("新建数字员工","New digital employee")}</button>}</div>
      {editor}
      {deletion&&<Drawer title={t("确认删除","Confirm deletion")} closeLabel={t("关闭","Close")} busy={busy} onClose={()=>{setDeletion(null);setError("");}} footer={<><button disabled={busy} onClick={()=>{setDeletion(null);setError("");}}>{t("取消","Cancel")}</button><button className="non1-danger-primary" disabled={busy} onClick={()=>void perform(async()=>{await api(`/${deletion.kind}/${deletion.row.id}`,{expected_version:deletion.row.version},"DELETE");setDeletion(null);})}>{t("删除","Delete")}</button></>}><p>{t("删除","Delete")} <strong>{deletion.row.name}</strong>？</p><p>{t("记录将移入回收站，历史保留，可恢复。恢复后为停用状态，需明确启用。","The record moves to the recycle bin and can be restored. History is retained. Restored records remain inactive until explicitly enabled.")}</p><p>{t("仍有部门、成员或数字员工关联时，服务端会阻止删除并提示处理。","Deletion is blocked while department, person or digital employee references remain.")}</p>{error&&<div className="non1-error" role="alert">{en?error:errors[error]||error}</div>}</Drawer>}
      {section==="overview"&&<><div className="non1-grid non1-metrics"><article className="wb-card"><span>{t("数字员工","Digital employees")}</span><strong>{data.employees.length}</strong></article><article className="wb-card"><span>{t("已启用","Active")}</span><strong>{data.employees.filter(e=>e.state==="active").length}</strong></article><article className="wb-card"><span>{t("执行记录","Execution records")}</span><strong>{data.work_total}</strong></article></div><h2>{t("近期执行","Recent executions")}</h2>{workList()}</>}
      {section==="work"&&workList()}
      {!page?.live&&<section className="wb-card"><h2>{page?t("尚未开放","Not available yet"):t("找不到这个地址","This address was not found")}</h2><p>{page?t("入口已预留，接入真实服务后开放。","This entry is reserved until its service is connected."):t("请选择左侧菜单继续。","Choose a page from the navigation.")}</p></section>}
      {section==="organization"&&<OrganizationPanel departments={data.departments} members={data.members} admin={admin} manageHierarchy={data.access.manage_hierarchy} busy={busy} en={en} deletedDepartments={data.deleted_departments||[]} deletedMembers={data.deleted_members||[]} onDelete={openDelete} onRestore={(kind,row)=>void perform(async()=>{await api(`/${kind}/${row.id}/restore`,{expected_version:row.version});})} onDepartment={(row,parent)=>{setDirty(false);setError("");setEdit(row);setDefaultParent(parent);setForm("department");}} onMember={(row,department)=>{setDirty(false);setError("");setEdit(row);setDefaultDepartment(department);setForm("member");}}/>}
      {section==="employees"&&<>
      {!data.employees.length&&<p>{t("尚无数字员工。请先在组织与成员中建立部门和负责人，再从岗位模板创建。","No digital employees yet. Set up a department and owner, then create from a role template.")}</p>}
      <div className="non1-grid">{data.employees.map(e=><article className="wb-card" key={e.id}><h2>{e.definition.name}</h2><span className="wb-badge">{label(e.state)}</span><p>{e.definition.role} · {departmentName(e.assignment.department_id)}</p><p>{t("负责人","Owner")}: {memberName(e.assignment.owner_id)}</p><p>{e.definition.responsibilities}</p><small>{t("草稿版本","Draft revision")} {e.draft} · {t("发布版本","Published revision")} {e.active||"—"}</small><div className="non1-actions">{admin&&e.state!=="disabled"&&<><button disabled={busy||e.state==="disabling"} onClick={()=>void openEmployee(e,"trial")}>{t("试运行","Trial")}</button><button disabled={busy||e.state==="disabling"||e.active===e.draft} onClick={()=>void perform(async()=>{await api(`/employees/${e.id}/publish`,{expected_version:e.version});})}>{t("启用","Activate")}</button>{e.state==="active"&&<button disabled={busy} onClick={()=>void openEmployee(e,"submit")}>{t("发起工作","Start work")}</button>}<button disabled={busy} onClick={()=>{if(window.confirm(t("停用将撤销此员工执行授权，历史保留。继续？","Disable this employee and revoke execution authority? History is retained.")))void perform(async()=>{await api(`/employees/${e.id}/disable`,{expected_version:e.version});setInputs([]);setSelected(null);setRun(null);});}}>{t("停用","Disable")}</button></>}<button onClick={()=>void perform(async()=>{setSelected(e);setHistory(await api(`/employees/${e.id}`));setInputs([]);setRun(null);})}>{t("历史","History")}</button></div></article>)}</div>
      {selected&&<section className="wb-card"><h2>{selected.definition.name}</h2>{inputs.length>0&&admin&&<form className="non1-form" onSubmit={e=>{e.preventDefault();const body=Object.fromEntries(new FormData(e.currentTarget));void perform(async()=>{const receipt=await api<{run_id:string}>(`/employees/${selected.id}/${action}`,{...body,key:runKey});setHistory(await api(`/employees/${selected.id}`));setRun(await api(`/employees/${selected.id}/runs/${receipt.run_id}`));});}}><label>{t("工作类型","Work type")}<select name="work_type">{Object.keys(selected.definition.bindings).map(x=><option key={x}>{x}</option>)}</select></label><label>{t("登记输入","Registered input")}<select name="sample">{inputs.map(x=><option key={x.id} value={x.id}>{x.name||x.title||x.id}</option>)}</select></label><label>{t("工作目标","Goal")}<textarea name="goal" required maxLength={4000}/></label><button disabled={busy} className="wb-primary">{action==="trial"?t("提交试运行","Submit trial"):t("提交工作","Submit work")}</button></form>}
      <h3>{t("执行历史","Execution history")}</h3>{history?.requests.map(x=><div className="non1-history" key={x.key}><span>{x.kind==="trial"?t("试运行","Trial"):t("工作","Work")} · {x.run_id||t("提交待对账","Submission unconfirmed")}</span><button disabled={busy||!x.run_id||(selected.state==="disabled"&&!x.observation)} onClick={()=>selected.state==="disabled"?setRun(JSON.parse(x.observation||"{}")):void perform(async()=>{setRun(await api(`/employees/${selected.id}/runs/${x.run_id}`));setHistory(await api(`/employees/${selected.id}`));})}>{selected.state==="disabled"?t("查看历史观测","View saved observation"):t("查询状态与成果","Inspect run & results")}</button>{x.observed_at&&<small>{t("最近观测","Last observation")}: {new Date(x.observed_at*1000).toLocaleString()} · {label(JSON.parse(x.observation||"{}").state||"unknown")}</small>}</div>)}
      {run&&<div><h3>{label(run.state)}{selected.state==="disabled"?t(" · 历史观测"," · Saved observation"):""}</h3><p>{run.verified_result?.summary}</p><p>{t("成果数量","Artifacts")}: {run.artifacts?.length||0}</p><p>{selected.state==="disabled"?t("员工已停用，此处保留最后一次观测及成果。","Employee disabled; showing the last saved observation and results."):t("再次查询可更新当前状态；查询失败不会重派任务。","Inspect again to refresh. Failed observations never redispatch work.")}</p><details><summary>{t("执行与成果详情","Execution and artifact details")}</summary><pre>{JSON.stringify(run,null,2)}</pre></details></div>}</section>}
      </>}
      </>}
    </main></div>
  </div>;
}
