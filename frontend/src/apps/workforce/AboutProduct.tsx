import {useState} from 'react';
import ReactMarkdown from 'react-markdown';
import Drawer from '../../components/Drawer';

declare const __NON1_VERSION__:string;
declare const __NON1_LICENSE__:string;

export default function AboutProduct({en}:{en:boolean}) {
 const [open,setOpen]=useState(false);
 return <><AboutSummary en={en} onOpen={()=>setOpen(true)}/>
 {open&&<AboutDialog en={en} onClose={()=>setOpen(false)}/>}</>;
}

export function AboutSummary({en,onOpen}:{en:boolean;onOpen:()=>void}) {
 return <button type="button" className="non1-about-link" aria-haspopup="dialog" onClick={onOpen}>
 <span className="non1-about-heading"><span>{en?'About':'关于'} <span className="non1-about-version">v{__NON1_VERSION__}</span></span><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg></span>
 <span className="non1-about-meta"><span>© ECNU</span><span>{en?'License unverified':'授权未核验'}</span></span>
 </button>;
}

export function AboutDialog({en,onClose}:{en:boolean;onClose:()=>void}) {
 const close=en?'Close':'关闭';
 return <Drawer title={en?'About No.N+1':'关于 No.N+1'} closeLabel={close} onClose={onClose} footer={<button type="button" onClick={onClose}>{close}</button>}>
 <div className="non1-about-product"><h3>No.N+1</h3><p>{en?'Digital workforce service platform':'数字员工服务平台'}</p>
 <dl><div><dt>{en?'Version':'版本'}</dt><dd>{__NON1_VERSION__}</dd></div>
 <div><dt>{en?'Copyright':'版权'}</dt><dd>© {en?'East China Normal University (ECNU)':'华东师范大学（ECNU）'}</dd></div>
 <div><dt>{en?'Product license status':'产品授权状态'}</dt><dd>{en?'License service not connected':'许可服务未接入'}</dd></div></dl>
 <p className="wb-muted">{en?'Personal and internal organizational use is free under the source license. Development or delivery for others, redistribution and external commercial services require written authorization.':'个人及组织内部自用免费；代开发、代交付、二次分发和对外商业服务须取得书面商业授权。'}</p>
 <p className="wb-muted">{en?'Commercial entitlements and expiry are not currently verified. Account permissions are managed under Groups & access.':'当前尚未核验商业授权范围与有效期。账号操作权限在“用户组与权限”管理。'}</p>
 <p className="wb-muted">{en?'Execution and governance powered by DiOS':'由 DiOS 提供执行与治理能力'}</p><h3>{en?'Source license (Chinese)':'源码使用许可'}</h3><div className="non1-license-text"><ReactMarkdown>{__NON1_LICENSE__}</ReactMarkdown></div>
 </div></Drawer>;
}
