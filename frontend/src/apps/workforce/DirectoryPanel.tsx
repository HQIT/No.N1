import {useState} from 'react';
import Drawer from '../../components/Drawer';
import EmptyState from '../../components/EmptyState';
import PageActions from './PageActions';

type RecordView={name:string;active:boolean|number;department_id?:string;parent_id?:string|null;memberships?:{department_id:string}[]};
type Operation={id:string;kind:string;resource:string;exists:boolean;before:RecordView|null;value:RecordView};
type Plan={id:string;source:string;status:string;expires_at:number;counts:{users:number;groups:number};changes:{kind:string;resource:string;name:string;action:string}[];conflicts:{resource:string;code:string}[];operations:Operation[]};
type Source={id:string;name:string;history:{id:string;created_at:number;status:string}[]};
const messages:Record<string,[string,string]>={
 DIRECTORY_MISSING_RECORD:['来源记录缺失，请确认来源范围；不会自动删除。','A known source record is missing. Check source scope; no automatic deletion.'],
 DIRECTORY_DEPARTMENT_MAPPING_REQUIRED:['人员尚未映射到部门。','A department mapping is required for this person.'],
 DIRECTORY_LOCAL_DEPARTMENT_CONFLICT:['同级已有同名本地部门，需要处理映射冲突。','A local department with this name already exists under the same parent.'],
 DIRECTORY_DEPARTMENT_GROUP_MISSING:['映射的部门组不在来源结果中。','A mapped department group is absent from the source.'],
 DIRECTORY_OLDER_SOURCE_VERSION:['来源版本早于已同步版本。','The source version is older than the imported version.'],
 DIRECTORY_LOCAL_CHANGED:['本地资料已变化，请重新预览。','Local records changed. Generate a new preview.'],
 DIRECTORY_SOURCE_CHANGED:['来源资料已变化，请重新预览。','Source records changed. Generate a new preview.'],
 DIRECTORY_CONFIGURATION_CHANGED:['目录配置已变化，请重新预览。','Directory configuration changed. Generate a new preview.'],
 DIRECTORY_PLAN_EXPIRED:['预览已过期，请重新生成。','The preview expired. Generate a new preview.'],
 DIRECTORY_PLAN_SUPERSEDED:['已有更新的预览，请打开最新记录。','A newer preview is available. Open the latest record.'],
 DIRECTORY_CONFLICTS_REQUIRE_REVIEW:['请先处理冲突，再重新预览。','Resolve conflicts and generate a new preview.'],
 SCIM_UNAVAILABLE:['目录服务暂时不可用，稍后可重试。','The directory service is unavailable. Retry later.'],
 SCIM_RATE_LIMITED:['目录服务限流，请稍后重试。','The directory service is rate limited. Retry later.'],
 SCIM_AUTH_DENIED:['目录凭据无效或权限不足，请联系管理员。','Directory credentials or permissions need administrator attention.'],
 SCIM_COLLECTION_CHANGED:['读取期间目录发生变化，请重试。','The directory changed during reading. Retry.'],
 INCOMPLETE_DIRECTORY_SNAPSHOT:['目录数据不完整，本次未应用变更。','Directory data is incomplete. No changes were applied.'],
 LEADER_IN_USE:['该成员仍是部门负责人，请先调整负责人。','This person is still a department lead. Reassign the lead first.'],
 OWNER_IN_USE:['该成员仍关联执行中的员工，请先处理已有绑定。','This person still owns an enabled employee. Resolve that binding first.']
};
export default function DirectoryPanel({en,api,refresh}:{en:boolean;api:<T>(path:string,body?:unknown,method?:string)=>Promise<T>;refresh:()=>Promise<void>}){
 const t=(zh:string,english:string)=>en?english:zh;
 const [open,setOpen]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [sources,setSources]=useState<Source[]>([]),[plan,setPlan]=useState<Plan|null>(null);
 async function act(operation:()=>Promise<void>){setBusy(true);setError('');try{await operation();}catch(e){setError(e instanceof Error?e.message:'SERVICE_UNAVAILABLE');}finally{setBusy(false);}}
 const explain=(code:string)=>messages[code]?.[en?1:0]||code;
 const names=new Map(plan?.operations.filter(o=>o.kind==='groups').map(o=>[o.id,o.value.name]));
 const affiliation=(value:RecordView)=>value.memberships?.map(m=>names.get(m.department_id)||m.department_id).join(' / ')|| (value.parent_id?names.get(value.parent_id)||value.parent_id:t('企业根组织','Enterprise root'));
 const action=(value:string)=>({create:t('新增','Create'),update:t('变更','Update'),disable:t('停用','Disable')}[value]||value);
 return <><PageActions><button onClick={()=>{setOpen(true);void act(async()=>setSources(await api('/directory/sources')));}}>{t('目录互联','Directory sync')}</button></PageActions>{open&&<Drawer title={t('目录互联','Directory sync')} closeLabel={t('关闭','Close')} busy={busy} onClose={()=>setOpen(false)} footer={<><button disabled={busy} onClick={()=>setOpen(false)}>{t('关闭','Close')}</button>{plan&&<button className="wb-primary" disabled={busy||plan.status==='applied'||plan.conflicts.length>0} onClick={()=>void act(async()=>{setPlan(await api(`/directory/plans/${plan.id}/apply`,{}));await refresh();setSources(await api('/directory/sources'));})}>{plan.status==='applied'?t('已应用','Applied'):t('确认应用','Confirm & apply')}</button>}</>}>
 <p className="wb-muted">{t('从已配置的企业目录读取人员与组，预览后确认同步。外部维护字段在本地只读。','Read people and groups from configured enterprise directories, review changes, then confirm. Source-owned fields are read-only locally.')}</p>
 {error&&<div className="non1-error" role="alert">{explain(error)}</div>}
 {!sources.length&&!busy&&!error&&<EmptyState title={t('尚未配置目录源','No directory source configured')} description={t('请由部署管理员配置 SCIM 地址、只读凭据及部门映射。现有本地组织管理可以继续使用。','Ask your deployment administrator to configure the SCIM endpoint, read-only credentials and department mapping. Local organization management remains available.')}/>}
 {sources.map(s=><section className="directory-source" key={s.id}><div className="non1-actions"><strong>{s.name}</strong><button disabled={busy} onClick={()=>void act(async()=>{setPlan(null);setPlan(await api(`/directory/${encodeURIComponent(s.id)}/preview`,{}));setSources(await api('/directory/sources'));})}>{t('生成同步预览','Generate preview')}</button></div>{s.history.length>0&&<section aria-label={t('同步记录','Sync records')}><h3>{t('同步记录','Sync records')} ({s.history.length})</h3>{s.history.map(h=><button className="directory-history" key={h.id} disabled={busy} onClick={()=>void act(async()=>setPlan(await api(`/directory/plans/${h.id}`)))}>{new Date(h.created_at*1000).toLocaleString()} · {h.status==='applied'?t('已应用','Applied'):t('预览','Preview')}</button>)}</section>}</section>)}
 {busy&&<p role="status">{t('正在处理，请稍候…','Processing…')}</p>}
 {plan&&<section className="directory-preview"><h3>{t('同步预览','Sync preview')} · {sources.find(s=>s.id===plan.source)?.name||plan.source}</h3><p>{plan.counts.users} {t('位人员','people')} · {plan.counts.groups} {t('个组','groups')} · {plan.conflicts.length} {t('项冲突','conflicts')}</p><p className="wb-muted">{plan.status==='applied'?t('已保存同步结果。','Sync results saved.'):t('确认前会再次校验来源与本地版本。预览有效至：','Source and local versions are rechecked before applying. Preview valid until: ')+new Date(plan.expires_at*1000).toLocaleTimeString()}</p>
 {plan.conflicts.length>0&&<div role="alert" className="non1-error">{plan.conflicts.map((c,i)=><p key={i}>{explain(c.code)} <small>{c.resource}</small></p>)}</div>}
 <h4>{t('来源变更','Source changes')}</h4>{!plan.changes.length?<p>{t('来源数据无变化。','No source changes.')}</p>:<ul>{plan.changes.map(c=><li key={c.kind+c.resource}>{action(c.action)} · {c.name} · {c.kind==='users'?t('人员','Person'):t('组','Group')}</li>)}</ul>}
 <h4>{t('同步后的组织资料','Resulting organization records')}</h4>{plan.operations.map(o=><article className="directory-record" key={o.id}><strong>{o.value.name}</strong><small>{o.kind==='users'?t('人员','Person'):t('部门','Department')} · {t('来源 ID：','Source ID: ')}{o.resource}</small>{o.before&&<p className="wb-muted">{t('当前：','Current: ')}{o.before.name} · {affiliation(o.before)} · {o.before.active?t('启用','Active'):t('停用','Inactive')}</p>}<p>{t('同步后：','After sync: ')}{affiliation(o.value)} · {o.value.active?t('启用','Active'):t('停用','Inactive')}</p></article>)}
 </section>}
 </Drawer>}</>;
}
