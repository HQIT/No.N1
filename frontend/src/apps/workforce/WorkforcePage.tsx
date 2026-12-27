import {checkSessionResponse} from "./sessionBoundary";
import { useCallback, useEffect, useRef, useState } from "react";
import EmptyState from "../../components/EmptyState";
import {PageActionsContext} from "./pageActionsContext";
import Drawer from "../../components/Drawer";
import SpacePanel from "./SpacePanel";
import KnowledgePanel from "./KnowledgePanel";
import AboutProduct from "./AboutProduct";
import PreferencesControls from "../../components/PreferencesControls";
import { usePreferences } from "../../lib/preferences";
import "../workbench/workbench.css";
import "./workforce.css";
import { sections } from "./routes";
import EmployeePanel, {type Employee, type EmployeeDraft} from "./EmployeePanel";
import JobCatalog, {type Job, type JobTemplate} from "./JobCatalog";
import TemplatePanel from "./TemplatePanel";
import Navigation from "./Navigation";
import EmployeeHistory, {type History,type RunView} from "./EmployeeHistory";
import OrganizationPanel from "./OrganizationPanel";
import AuthorizationPanel from "./AuthorizationPanel";
import DirectoryPanel from "./DirectoryPanel";
import WorkPanel from "./WorkPanel";
import OperationsPanel from "./OperationsPanel";
import { descendants, departmentPath } from "./organizationModel";

type Department = {can_manage?:boolean;deleted_at?:string|null;id:string; name:string; parent_id:string|null; leader_id:string|null; active:number; version:number};
type Member = {can_assign_jobs?:boolean;memberships?:{job_id?:string|null;department_id:string;position:string;is_primary:boolean}[];can_edit?:boolean;deleted_at?:string|null;id:string; name:string; department_id:string; active:number; version:number};

type Work = {key:string;employee:string;revision:number;kind:string;run_id:string|null;goal:string;state:string;observed_at:number|null};
type LoginSession = {enabled:boolean;authenticated:boolean;csrf_token?:string;expires_at?:number};

type State = {jobs:Job[];employee_drafts?:EmployeeDraft[];access:{write_department_ids?:string[]|null;department_ids:string[]|null;manage_hierarchy:boolean};deleted_departments?:Department[];deleted_members?:Member[];work:Work[];work_total:number;organization:string;organization_root:{id:string;name:string;version:number}|null; actor:string; role:string; departments:Department[]; members:Member[]; employees:Employee[]; templates:JobTemplate[]; accounts:string[]};
const status:Record<string,[string,string]> = {draft:["草稿","Draft"],active:["已启用","Active"],disabling:["停用对账中","Disabling"],disabled:["已停用","Disabled"],queued:["排队中","Queued"],running:["执行中","Running"],succeeded:["已完成","Succeeded"],failed:["失败","Failed"],cancelled:["已取消","Cancelled"],unconfirmed:["待查询","Not observed"]};
const errors:Record<string,string> = {NO_APPLICATION_ACCESS:"当前账号尚未分配有效的平台权限，请联系组织管理员。",JOB_INACTIVE:"该岗位已停用，不能新增任职。",DIRECTORY_MANAGED_FIELD:"此记录由外部目录维护，请在来源系统修改后同步。",SESSION_EXPIRED:"登录已失效，请重新登录。",LOGIN_FAILED:"登录未完成，请重试。",ACCOUNT_NOT_AUTHORIZED:"该账号尚未获得 No.N+1 访问权限，请联系企业管理员。",IDENTITY_UNAVAILABLE:"登录服务暂时不可用，请稍后重试。",LOGOUT_FAILED:"退出未完成，请重试。",CSRF_REQUIRED:"页面会话已变化，请刷新后重试。",INVALID_MEMBERSHIPS:"主部门必须在任职列表中，部门不能重复。",MEMBERSHIP_EXECUTION_IN_USE:"该任职仍关联未停用的数字员工，请先停用并完成执行授权撤销，再解除任职。",ORGANIZATION_SETUP_REQUIRED:"请先完成企业初始化。",DEPARTMENT_DELETE_REFERENCED:"该部门仍有关联的下级部门、成员或数字员工，请先处理关联。",MEMBER_DELETE_REFERENCED:"该成员仍是部门负责人或数字员工负责人，请先调整关联。",ORGANIZATION_OBJECT_DELETED:"记录已删除，请先从回收站恢复。",ORGANIZATION_OBJECT_NOT_DELETED:"该记录已恢复，请刷新。",ORGANIZATION_OBJECT_INACTIVE:"所属部门已停用，请先启用。",DEPARTMENT_ACCESS_DENIED:"你没有该部门的访问权限",ORGANIZATION_ADMIN_REQUIRED:"部门层级由组织管理员维护",ACCOUNT_ACCESS_DENIED:"该执行身份未分配给你的管理范围",ADMIN_REQUIRED:"当前账号只有查看权限",SUCCESSFUL_TRIAL_REQUIRED:"请先完成当前版本的试运行",DEPARTMENT_CYCLE:"部门不能移到自身或其下级",DEPARTMENT_IN_USE:"请先转移子部门、成员和数字员工",OWNER_IN_USE:"请先停用该负责人管理的数字员工",LEADER_IN_USE:"请先更换部门负责人",ORGANIZATION_VERSION_CONFLICT:"数据已变化，请刷新后重试",AUTHENTICATION_REQUIRED:"请使用有效的 No.N+1 管理凭据",ACCOUNT_ALREADY_ASSIGNED:"执行身份已被使用，请刷新",EMPLOYEE_NOT_ACTIVE:"员工尚未启用或已停用",RUN_NOT_LINKED:"该任务不属于此员工",ORIGIN_DENIED:"当前页面来源未获准连接管理服务"};

export default function WorkforcePage({sub,navigate=(path:string)=>{window.location.href=path;}}:{sub:string;navigate?:(path:string)=>void}) {
  const {locale}=usePreferences();
  const en=locale==="en";
  const t=(cn:string,english:string)=>en?english:cn;
  const [actionHost,setActionHost]=useState<HTMLDivElement|null>(null);
  const [token,setToken]=useState(""); const [login,setLogin]=useState("");
  const [session,setSession]=useState<LoginSession|null>(null);
  const generation=useRef(0);
  const [data,setData]=useState<State|null>(null);const [error,setError]=useState("");const [busy,setBusy]=useState(false);
  const [form,setForm]=useState<"organization"|"department"|"member"|null>(null);
  const [jobMember,setJobMember]=useState<Member|null>(null);
  const [traceWork,setTraceWork]=useState("");
  const [dirty,setDirty]=useState(false);
  const [deletion,setDeletion]=useState<{kind:"departments"|"members";row:Department|Member}|null>(null);
  const [defaultParent,setDefaultParent]=useState("");const [defaultDepartment,setDefaultDepartment]=useState("");
  const [edit,setEdit]=useState<Department|Member|null>(null);
  const [selected,setSelected]=useState<Employee|null>(null);const [action,setAction]=useState<"trial"|"submit">("trial");
  const [inputs,setInputs]=useState<{id:string;name?:string;title?:string}[]>([]);
  const [history,setHistory]=useState<History|null>(null);const [run,setRun]=useState<RunView|null>(null);
  const [runKey,setRunKey]=useState(()=>crypto.randomUUID());
  const section=sub;
  const page=sections.find(x=>x.id===section);
  const clearSession=useCallback(()=>{
    generation.current++;setTraceWork("");setToken("");setLogin("");setData(null);setSelected(null);setHistory(null);
    setRun(null);setJobMember(null);setForm(null);setEdit(null);setInputs([]);setDeletion(null);setDirty(false);
    setSession(s=>s?{enabled:s.enabled,authenticated:false}:s);
  },[]);
  const loadSession=useCallback(async()=>{
    const epoch=generation.current;
    const response=await fetch('/api/v1/auth/session',{credentials:'same-origin',cache:'no-store'});
    if(!response.ok)throw new Error('IDENTITY_UNAVAILABLE');
    const current:LoginSession=await response.json();if(epoch!==generation.current)throw new Error('SESSION_EXPIRED');setSession(current);return current;
  },[]);
  useEffect(()=>{
    const query=new URLSearchParams(window.location.search);
    if(query.has('login_error')){setError(query.get('login_error')==='ACCOUNT_NOT_AUTHORIZED'?'ACCOUNT_NOT_AUTHORIZED':'LOGIN_FAILED');query.delete('login_error');window.history.replaceState(null,'',window.location.pathname+(query.size?'?'+query.toString():''));}
    void loadSession().catch(e=>setError(e.message));
  },[loadSession]);
  useEffect(()=>{
    if(!session?.authenticated)return;
    let live=true;
    const check=()=>{void loadSession().then(s=>{if(!live)return;if(!s.authenticated){clearSession();setError('SESSION_EXPIRED');}else setError(e=>e==='IDENTITY_UNAVAILABLE'?'':e);}).catch(()=>{if(live)setError('IDENTITY_UNAVAILABLE');});};
    // Polling observes expiry; only actual interaction extends the idle deadline.
    const interval=window.setInterval(check,30000);
    let lastActivity=0;
    let pending=false;
    const activity=(event:Event)=>{
      if(!event.isTrusted||document.visibilityState!=='visible'||pending||Date.now()-lastActivity<60000)return;
      pending=true;
      const epoch=generation.current;
      void fetch('/api/v1/auth/activity',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token||''},body:'{}'})
        .then(async response=>{
          if(!live||epoch!==generation.current)return;
          if(response.status===401){clearSession();setError('SESSION_EXPIRED');return;}
          if(!response.ok)throw new Error('IDENTITY_UNAVAILABLE');
          const current:LoginSession=await response.json();
          if(live&&epoch===generation.current){setSession(current);lastActivity=Date.now();setError(e=>e==='IDENTITY_UNAVAILABLE'?'':e);}
        }).catch(()=>{if(live)setError('IDENTITY_UNAVAILABLE');}).finally(()=>{pending=false;});
    };
    window.addEventListener('pointerdown',activity);
    window.addEventListener('keydown',activity);
    return()=>{live=false;window.clearInterval(interval);window.removeEventListener('pointerdown',activity);window.removeEventListener('keydown',activity);};
  },[session?.authenticated,session?.csrf_token,loadSession,clearSession]);
  const api=useCallback(async <T,>(path:string,body?:unknown,method="POST"):Promise<T>=>{
    const current=generation.current;
    const response=await fetch(`/api/v1${path}`,{credentials:'same-origin',method:body===undefined?"GET":method,headers:{...(token?{Authorization:`Bearer ${token}`}:{'X-CSRF-Token':session?.csrf_token||''}),"Content-Type":"application/json"},...(body===undefined?{}:{body:JSON.stringify(body)})});
    if(response.ok&&/^(application\/octet-stream|text\/csv)/i.test(response.headers.get("content-type")||"")){const blob=await response.blob();if(current!==generation.current)throw new Error("SESSION_EXPIRED");return blob as T;}
    const payload=await response.json().catch(()=>({error:"SERVICE_UNAVAILABLE"}));
    checkSessionResponse(current,generation.current,response.status,payload?.error,reason=>{
      clearSession();
      setError(reason);
    });
    if(!response.ok)throw new Error(typeof payload.error==="string"?payload.error:typeof payload.detail==="string"?payload.detail:`HTTP ${response.status}`);
    return payload;
  },[token,session?.csrf_token,clearSession]);
  const refresh=useCallback(async()=>setData(await api<State>("/state")),[api]);
  useEffect(()=>{if(!token&&!session?.authenticated)return;let live=true;api<State>("/state").then(x=>{if(live){setData(x);setError("");}}).catch(e=>{if(live)setError(e.message);});return()=>{live=false;};},[token,session?.authenticated,api]);
  async function signOut(){setBusy(true);try{
    if(session?.enabled){const response=await fetch('/api/v1/auth/logout',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':session.csrf_token||''},body:'{}'});if(!response.ok)throw new Error('LOGOUT_FAILED');}
    clearSession();setError('');
  }catch(e){setError(e instanceof Error?e.message:'LOGOUT_FAILED');}finally{setBusy(false);}}
  async function perform(operation:()=>Promise<void>){
    const epoch=generation.current;
    setBusy(true);setError("");
    try{await operation();if(epoch===generation.current)await refresh();}
    catch(e){if(epoch===generation.current)setError(e instanceof Error?e.message:"SERVICE_UNAVAILABLE");}
    finally{setBusy(false);}
  }
  async function openEmployee(e:Employee,kind:"trial"|"submit"){await perform(async()=>{setSelected(e);setAction(kind);setRun(null);setRunKey(crypto.randomUUID());setInputs(await api(`/employees/${e.id}/inputs`));setHistory(await api(`/employees/${e.id}`));});}
  const label=(value:string)=>status[value]?.[en?1:0]||value;
  const admin=data?.role==="admin";
  async function save(event:React.FormEvent<HTMLFormElement>){event.preventDefault();if(busy)return;const fields=new FormData(event.currentTarget);const values=Object.fromEntries(fields);delete values.additional_department_ids;for(const key of Object.keys(values))if(key.startsWith("position-"))delete values[key];await perform(async()=>{
    if(form==="organization")await api("/organization",{name:values.name,expected_version:data?.organization_root?.version||0},"PUT");
    else {const collection=form==="department"?"departments":"members";const body={...values,...(form==="department"?{parent_id:values.parent_id||null,leader_id:values.leader_id||null}:{}),active:values.active!=="false",expected_version:edit?.version||0,...(form==="member"?{memberships:[...new Set([String(values.department_id),...fields.getAll("additional_department_ids").map(String)])].map(id=>({department_id:id,position:String(fields.get(`position-${id}`)||"")}))}:{})};await api(`/${collection}${edit?`/${edit.id}`:""}`,body,edit?"PUT":"POST");}
    setForm(null);setEdit(null);setDirty(false);
  });}
  const departments=data?.departments.filter(d=>d.active&&d.can_manage!==false)||[];
  function go(path:string,work="") {setTraceWork(work);setDirty(false);setJobMember(null);setDeletion(null);setForm(null);setEdit(null);setSelected(null);setHistory(null);setInputs([]);setRun(null);navigate(path);}
  function follow(event:React.MouseEvent<HTMLAnchorElement>,path:string) {
    if(event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
    event.preventDefault();go(path);
  }
  function workList() {return <>
    <p className="wb-muted">{t("最近 100 条执行记录，共","Latest 100 execution records; total")} {data?.work_total||0} · {t("状态以标注的最近观测为准","States reflect their dated last observations")}</p>
    {!data?.work.length?<EmptyState title={t("暂无执行记录","No execution records")} description={t("从数字员工发起试运行或工作后，可在这里跟踪执行与成果。","Start a trial or work from a digital employee to track execution and results here.")}/>:data.work.map(w=><article className="wb-card non1-work" key={w.key}>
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
      {form!=="organization"&&(form==="department"?<><label>{t("上级部门","Parent department")}<select name="parent_id" defaultValue={(edit as Department)?.parent_id||defaultParent}><option value="">{t("顶层","Root")}</option>{departments.filter(x=>!edit||!descendants(data!.departments,edit.id).has(x.id)).map(d=><option key={d.id} value={d.id}>{departmentPath(data!.departments,d.id).map(x=>x.name).join(" / ")}</option>)}</select></label><label>{t("部门负责人","Department lead")}<select name="leader_id" defaultValue={(edit as Department)?.leader_id||""}><option value="">{t("暂不指定","Unassigned")}</option>{data.members.filter(x=>x.active).map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select></label></>:<label>{form==="member"?t("主部门","Primary department"):t("所属部门","Department")}<select name="department_id" required defaultValue={(edit as Member)?.department_id||defaultDepartment}><option value="">{t("选择部门","Choose department")}</option>{departments.map(d=><option key={d.id} value={d.id}>{departmentPath(data!.departments,d.id).map(x=>x.name).join(" / ")}</option>)}</select></label>)}
      {form==="member"&&<fieldset className="non1-affiliations"><legend>{t("部门任职（主部门自动包含）","Department affiliations (primary included)")}</legend>{departments.map(d=><div key={d.id} className="non1-affiliation"><label className="org-checkbox"><input type="checkbox" name="additional_department_ids" value={d.id} defaultChecked={(edit as Member)?.memberships?.some(m=>m.department_id===d.id)||false}/>{departmentPath(data.departments,d.id).map(x=>x.name).join(" / ")}</label><label>{t("任职说明（可选）","Assignment description (optional)")}<input name={`position-${d.id}`} maxLength={120} defaultValue={(edit as Member)?.memberships?.find(m=>m.department_id===d.id)?.position||""}/></label></div>)}</fieldset>}
      {edit&&<label>{t("状态","Status")}<select name="active" defaultValue={edit.active?"true":"false"}><option value="true">{t("启用","Active")}</option><option value="false">{t("停用","Inactive")}</option></select></label>}
      </fieldset></form>
  </Drawer>;
  return <PageActionsContext.Provider value={actionHost}><div className="workbench non1-management">
    <aside className="wb-sidebar">
      <a className="wb-brand" href="/" onClick={e=>follow(e,"/")}><span className="wb-brand-mark">N+</span><span>No.N+1<small>{t("数字员工服务平台","Digital workforce service platform")}</small></span></a>
      <div className="wb-org"><span className="wb-org-icon">N</span><span>{data?.organization||t("企业待初始化","Enterprise setup required")}<small>{data?.access.department_ids!==null&&data?t("已授权部门","Authorized departments"):t("组织管理范围","Organization scope")}</small></span></div>
      <Navigation showPages={Boolean(data?.organization_root)} manageAccess={data?.access.manage_hierarchy} section={section} en={en} follow={follow}/>
      <div className="wb-sidebar-bottom"><AboutProduct en={en}/></div>
    </aside>
    <div className="non1-body"><header className="non1-toolbar"><PreferencesControls />{data&&<span className="non1-account">{data.actor} · {data.role==="reader"?t("只读成员","Reader"):data.access.manage_hierarchy?t("组织管理员","Organization administrator"):t("部门管理员","Department administrator")} <button disabled={busy} onClick={()=>void signOut()}>{t("退出","Sign out")}</button></span>}</header>
    <main className="non1-content">
      <header className="non1-page-header"><div className="non1-page-title">      <h1>{page?(en?page.en:page.zh):t("页面不存在","Page not found")}</h1>
      <p className="wb-muted">{!page?.live?t("此功能尚未接入服务。","This function is not connected yet."):section==="knowledge"?t("查找员工可用的资料，查看内容及出处。","Find documents available to employees and inspect their sources."):section==="workspaces"?t("组织资料、员工、工作与成果，按部门权限协作。","Organize documents, employees and work results with department access."):section==="authorization"?t("配置用户组、身份关联及平台权限范围。","Configure groups, identity links and application permissions."):section==="jobs"?t("管理共同职责与任职要求。","Manage shared duties and job requirements."):section==="templates"?t("配置创建默认值，追溯每次版本变更。","Configure creation defaults and trace version changes."):section==="work"?t("分派工作，跟踪执行，查看每轮成果。","Assign work, track execution and inspect each round’s results."):section==="governance"?t("查看工作完成、用时与人工接管情况，追溯每轮执行。","Review work completion, elapsed time and takeovers, and trace each run."):section==="executions"?t("查看直接执行与试运行记录；每项工作的多轮执行可在工作详情中查看。","Browse direct executions and trials; each work item’s rounds are available in its details."):section!=="organization"&&section!=="employees"?t("当前组织的员工与执行记录。","Employees and execution records in the current organization."):section==="organization"?t("维护部门层级、真人成员与负责人。","Manage departments, people and responsible owners."):t("从岗位模板建档，试运行后启用，保留工作与成果历史。","Create from a job template, validate a trial, then activate with retained work history.")}</p>
      {data?.organization_root&&<p className="page-scope">{data.access.department_ids===null?t("整个组织","Entire organization"):t("已授权部门：","Authorized departments: ")+(data.departments.map(d=>d.name).join("、")||t("尚未分配","Not assigned"))}</p>}</div><div className="page-actions" role="group" aria-label={t("页面操作","Page actions")}>{data?.organization_root&&<><button disabled={busy} onClick={()=>void perform(refresh)}>{t("刷新","Refresh")}</button>{data.access.manage_hierarchy&&section==="organization"&&<button disabled={busy} onClick={()=>{setDirty(false);setError("");setEdit(null);setForm("organization");}}>{t("企业设置","Enterprise settings")}</button>}</>}<div className="page-extension-actions" ref={setActionHost}/></div></header>
      {error&&!form&&!deletion&&<div role="alert" className="non1-error">{en?error:errors[error]||error}</div>}
      {!data?(session===null?<section className="wb-card non1-form"><h2>{t("登录 No.N+1","Sign in to No.N+1")}</h2><p>{error?t("登录服务连接失败，请重试。","Unable to connect to the sign-in service. Please retry."):t("正在连接登录服务…","Connecting to the sign-in service…")}</p>{error&&<button onClick={()=>{setError('');void loadSession().catch(e=>setError(e.message));}}>{t("重试","Retry")}</button>}</section>:session.enabled?<section className="wb-card non1-form"><h2>{t("登录 No.N+1","Sign in to No.N+1")}</h2><p>{t("使用企业账号登录，访问已授权的组织、员工与工作。","Use your enterprise account to access authorized people, employees and work.")}</p><button className="wb-primary" disabled={session.authenticated&&!error} onClick={()=>{if(session.authenticated){void perform(refresh);return;}window.location.href='/api/v1/auth/login?next='+encodeURIComponent(window.location.pathname)+((error==='ACCOUNT_NOT_AUTHORIZED'||error==='NO_APPLICATION_ACCESS')?'&prompt=login':'');}}>{session.authenticated?(error?t("重试","Retry"):t("正在加载…","Loading…")):((error==="ACCOUNT_NOT_AUTHORIZED"||error==="NO_APPLICATION_ACCESS")?t("更换账号登录","Sign in with another account"):t("账号登录","Sign in"))}</button><small className="wb-muted">{t("账号由企业统一身份服务管理。退出将结束当前 No.N+1 会话。","Accounts are managed by your enterprise identity service. Signing out ends this No.N+1 session.")}</small></section>:<form className="non1-form wb-card" onSubmit={e=>{e.preventDefault();if(login===token)void perform(refresh);else setToken(login);}}><label>{t("No.N+1 管理凭据","No.N+1 management credential")}<input type="password" autoComplete="off" required value={login} onChange={e=>setLogin(e.target.value)}/></label><p>{t("使用平台管理员配置的凭据；仅在本页内存中保留。","Use the credential configured by your platform administrator. Kept in page memory only.")}</p><button className="wb-primary">{t("连接管理服务","Connect")}</button></form>):!data.organization_root?<section className="wb-card"><h2>{t("初始化企业","Set up your enterprise")}</h2><p>{t("此安装仅服务一家企业。填写企业名称后，再建立部门、成员与数字员工。","This installation serves one enterprise. Set its name, then add departments, people and digital employees.")}</p><button disabled={busy} onClick={()=>void perform(refresh)}>{t("刷新初始化状态","Refresh setup status")}</button>{data.access.manage_hierarchy?<form className="non1-form" onSubmit={e=>{e.preventDefault();const values=new FormData(e.currentTarget);void perform(async()=>{await api("/organization",{name:values.get("name"),expected_version:0},"PUT");});}}><fieldset disabled={busy}><label>{t("企业名称","Enterprise name")}<input name="name" required maxLength={120} autoComplete="organization"/></label><button className="wb-primary" disabled={busy}>{t("完成初始化","Complete setup")}</button></fieldset></form>:<p>{t("请联系企业管理员完成初始化。","Ask your enterprise administrator to complete setup.")}</p>}</section>:<>


      {editor}
      {section==="knowledge"&&<KnowledgePanel api={api} en={en} refreshSignal={data} employees={data.employees}/> }
      {section==="workspaces"&&<SpacePanel api={api} en={en} departments={data.departments} employees={data.employees} refreshSignal={data}/> }
      {jobMember&&<Drawer title={t('任职岗位','Job assignments')+' · '+jobMember.name} closeLabel={t('关闭','Close')} onClose={()=>setJobMember(null)} busy={busy} footer={<><button onClick={()=>setJobMember(null)}>{t('取消','Cancel')}</button><button form="member-jobs" type="submit" className="wb-primary" disabled={busy}>{t('保存','Save')}</button></>}><p className="wb-muted">{t('岗位描述职责；选择岗位不会授予权限。','Jobs describe duties. Assigning a job does not grant access.')}</p><form id="member-jobs" className="non1-form" onSubmit={e=>{e.preventDefault();const f=new FormData(e.currentTarget);void perform(async()=>{await api(`/members/${jobMember.id}/jobs`,{expected_version:jobMember.version,assignments:jobMember.memberships?.map(m=>({department_id:m.department_id,job_id:f.get(m.department_id)||null}))},'PUT');setJobMember(null);});}}>{jobMember.memberships?.map(m=><label key={m.department_id}>{departmentPath(data.departments,m.department_id).map(d=>d.name).join(' / ')}<select name={m.department_id} defaultValue={m.job_id||''}><option value="">{t('未指定岗位','No job')}</option>{data.jobs.filter(j=>j.active||j.id===m.job_id).map(j=><option key={j.id} value={j.id}>{j.name}{!j.active?t('（已停用）',' (inactive)'):''}</option>)}</select></label>)}</form>{error&&<p role="alert">{error}</p>}</Drawer>}
      {section==='authorization'&&(data.access.manage_hierarchy?<AuthorizationPanel api={api} en={en} members={data.members} departments={data.departments} actor={data.actor} refreshSignal={data}/>:<p>{t('权限配置由组织管理员维护。','An organization administrator manages access.')}</p>)}
      {deletion&&<Drawer title={t("确认删除","Confirm deletion")} closeLabel={t("关闭","Close")} busy={busy} onClose={()=>{setDeletion(null);setError("");}} footer={<><button disabled={busy} onClick={()=>{setDeletion(null);setError("");}}>{t("取消","Cancel")}</button><button className="non1-danger-primary" disabled={busy} onClick={()=>void perform(async()=>{await api(`/${deletion.kind}/${deletion.row.id}`,{expected_version:deletion.row.version},"DELETE");setDeletion(null);})}>{t("删除","Delete")}</button></>}><p>{t("删除","Delete")} <strong>{deletion.row.name}</strong>？</p><p>{t("记录将移入回收站，历史保留，可恢复。恢复后为停用状态，需明确启用。","The record moves to the recycle bin and can be restored. History is retained. Restored records remain inactive until explicitly enabled.")}</p><p>{t("仍有部门、成员或数字员工关联时，服务端会阻止删除并提示处理。","Deletion is blocked while department, person or digital employee references remain.")}</p>{error&&<div className="non1-error" role="alert">{en?error:errors[error]||error}</div>}</Drawer>}
      {section==="overview"&&<><div className="non1-grid non1-metrics"><article className="wb-card"><span>{t("数字员工","Digital employees")}</span><strong>{data.employees.filter(e=>e.state!=='deleted').length+(data.employee_drafts?.filter(e=>e.state!=='deleted').length||0)}</strong></article><article className="wb-card"><span>{t("已启用","Active")}</span><strong>{data.employees.filter(e=>e.state==="active").length}</strong></article><article className="wb-card"><span>{t("执行记录","Execution records")}</span><strong>{data.work_total}</strong></article></div><h2>{t("近期执行","Recent executions")}</h2>{workList()}</>}
      {section==="work"&&<WorkPanel api={api} en={en} admin={!!admin} employees={data.employees} departments={data.departments} refreshSignal={data} initialWork={traceWork}/>}
      {section==="governance"&&<OperationsPanel api={api} en={en} employees={data.employees} jobs={data.jobs} departments={data.departments} refreshSignal={data} onTrace={id=>go("/work",id)}/>}
      {section==="executions"&&workList()}
      {!page?.live&&<EmptyState title={page?t("尚未开放","Not available yet"):t("找不到这个地址","This address was not found")} description={page?t("此功能将在接入真实服务后开放。","This feature will be available when its service is connected."):t("请选择左侧菜单继续。","Choose a page from the navigation.")}/> }
      {section==="organization"&&data.access.manage_hierarchy&&<DirectoryPanel en={en} api={api} refresh={refresh}/>}
      {section==="organization"&&<OrganizationPanel jobs={data.jobs} onJobs={setJobMember} departments={data.departments} members={data.members} admin={admin} manageHierarchy={data.access.manage_hierarchy} busy={busy} en={en} deletedDepartments={data.deleted_departments||[]} deletedMembers={data.deleted_members||[]} onDelete={openDelete} onRestore={(kind,row)=>void perform(async()=>{await api(`/${kind}/${row.id}/restore`,{expected_version:row.version});})} onDepartment={(row,parent)=>{setDirty(false);setError("");setEdit(row);setDefaultParent(parent);setForm("department");}} onMember={(row,department)=>{setDirty(false);setError("");setEdit(row);setDefaultDepartment(department);setForm("member");}}/>}
      {section==="jobs"&&<JobCatalog jobs={data.jobs||[]} manage={data.access.manage_hierarchy} en={en} api={api} refresh={refresh}/>}
      {section==="templates"&&<TemplatePanel jobs={data.jobs||[]} templates={data.templates} manage={data.access.manage_hierarchy} en={en} api={api} refresh={refresh}/>}
      {section==="employees"&&<>
      <EmployeePanel jobs={data.jobs||[]} manageCatalog={data.access.manage_hierarchy} employees={data.employees} drafts={data.employee_drafts||[]} departments={data.departments} templates={data.templates} accounts={data.accounts} admin={admin} en={en} api={api} refresh={refresh} onRun={(e,k)=>void openEmployee(e,k)} onHistory={e=>void perform(async()=>{setSelected(e);setHistory(await api(`/employees/${e.id}`));setInputs([]);setRun(null);})}/>
      {selected&&<Drawer title={selected.definition.name} closeLabel={t("关闭","Close")} busy={busy} onClose={()=>{setSelected(null);setInputs([]);setRun(null);}} footer={<button onClick={()=>setSelected(null)}>{t("关闭","Close")}</button>}>{inputs.length>0&&admin&&selected.can_manage!==false&&<form className="non1-form" onSubmit={e=>{e.preventDefault();const body=Object.fromEntries(new FormData(e.currentTarget));void perform(async()=>{const receipt=await api<{run_id:string}>(`/employees/${selected.id}/${action}`,{...body,key:runKey});setHistory(await api(`/employees/${selected.id}`));setRun(await api(`/employees/${selected.id}/runs/${receipt.run_id}`));});}}><label>{t("工作类型","Work type")}<select name="work_type">{Object.keys(selected.definition.bindings).map(x=><option key={x}>{x}</option>)}</select></label><label>{t("登记输入","Registered input")}<select name="sample">{inputs.map(x=><option key={x.id} value={x.id}>{x.name||x.title||x.id}</option>)}</select></label><label>{t("工作目标","Goal")}<textarea name="goal" required maxLength={4000}/></label><button disabled={busy} className="wb-primary">{action==="trial"?t("提交试运行","Submit trial"):t("提交工作","Submit work")}</button></form>}
      <EmployeeHistory key={selected.id} history={history} run={run} stopped={["disabled","deleted"].includes(selected.state)} busy={busy} en={en} label={label} onInspect={x=>["disabled","deleted"].includes(selected.state)?setRun(JSON.parse(x.observation||"{}")):void perform(async()=>{setRun(await api(`/employees/${selected.id}/runs/${x.run_id}`));setHistory(await api(`/employees/${selected.id}`));})}/></Drawer>}
      </>}
      </>}
    </main></div>
  </div></PageActionsContext.Provider>;
}
