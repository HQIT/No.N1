import {useEffect, useRef, useState, type ReactNode} from 'react';
import {AboutDialog} from './AboutProduct';
import Chevron from '../../components/Chevron';
import {sections,navigationGroups} from './routes';

function NavigationGroup({group,section,en,children,prefix}:{prefix:string;group:typeof navigationGroups[number];section:string;en:boolean;children:ReactNode}){
 const active=group.pages.has(section);
 const [collapsedAt,setCollapsedAt]=useState<string|null>(null);
 const [expanded,setExpanded]=useState(false);
 const open=active?collapsedAt!==section:expanded;
 return <div className="navigation-group"><button type="button" className={active?'current-group':''} aria-expanded={open} aria-controls={`${prefix}-${group.id}-navigation`} onClick={()=>{if(active)setCollapsedAt(open?section:null);else setExpanded(!open);}}>{en?group.en:group.zh}<Chevron open={open}/></button><div id={`${prefix}-${group.id}-navigation`} className="navigation-children" hidden={!open}>{children}</div></div>;
}
export default function Navigation({section,en,follow,manageAccess=false,showPages=true}:{showPages?:boolean;manageAccess?:boolean;section:string;en:boolean;follow:(event:React.MouseEvent<HTMLAnchorElement>,path:string)=>void}){
 const [mobileOpen,setMobileOpen]=useState(false);
 const [aboutOpen,setAboutOpen]=useState(false);
 const dialog=useRef<HTMLDialogElement>(null);
 useEffect(()=>{
  if(!mobileOpen)return;
  const panel=dialog.current!;const opener=document.activeElement;const overflow=document.body.style.overflow;
  panel.showModal();document.body.style.overflow='hidden';
  const desktop=window.matchMedia('(min-width:761px)');
  const closeOnDesktop=()=>{if(desktop.matches)setMobileOpen(false);};
  desktop.addEventListener('change',closeOnDesktop);
  return ()=>{desktop.removeEventListener('change',closeOnDesktop);panel.close();document.body.style.overflow=overflow;if(opener instanceof HTMLElement&&opener.isConnected)opener.focus();};
 },[mobileOpen]);
 function link(item:typeof sections[number]){return <a key={item.id} className={section===item.id?'active':''} aria-current={section===item.id?'page':undefined} href={item.path} onClick={e=>{follow(e,item.path);if(!e.metaKey&&!e.ctrlKey)setMobileOpen(false);}}>{en?item.en:item.zh}{!item.live&&<small>{en?'Not available':'未开放'}</small>}</a>;}
 function items(prefix:string){return sections.filter(item=>item.id!=="authorization"||manageAccess).map(item=>{
  const group=navigationGroups.find(g=>g.pages.has(item.id));
  if(!group)return link(item);
  if(sections.find(s=>group.pages.has(s.id))?.id!==item.id)return null;
  return <NavigationGroup key={group.id} prefix={prefix} group={group} section={section} en={en}>{sections.filter(s=>group.pages.has(s.id)&&(s.id!=="authorization"||manageAccess)).map(link)}</NavigationGroup>;
 });}
 return <><button type="button" className="mobile-navigation-toggle" aria-label={en?'Open navigation':'打开导航'} title={en?'Open navigation':'打开导航'} aria-haspopup="dialog" aria-controls="mobile-navigation" aria-expanded={mobileOpen} onClick={()=>setMobileOpen(true)}><svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg></button>
 <nav id="main-navigation" aria-label={en?'Main navigation':'主导航'}>{showPages&&items('desktop')}</nav>
 {mobileOpen&&<dialog ref={dialog} id="mobile-navigation" className="non1-navigation-dialog" aria-label={en?'Main navigation':'主导航'} aria-modal="true" onCancel={e=>{e.preventDefault();setMobileOpen(false);}} onClick={e=>{if(e.target===e.currentTarget){const r=e.currentTarget.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)setMobileOpen(false);}}}>
 <header><div><strong>No.N+1</strong><span>{en?'Navigation':'导航'}</span></div><button type="button" aria-label={en?'Close navigation':'关闭导航'} onClick={()=>setMobileOpen(false)}><svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="m6 6 12 12M18 6 6 18"/></svg></button></header>
 <nav aria-label={en?'Navigation destinations':'导航页面'}>{showPages&&items('mobile')}</nav>
 <footer><button type="button" className="non1-about-link" aria-haspopup="dialog" onClick={()=>{setMobileOpen(false);setAboutOpen(true);}}>{en?'About No.N+1':'关于 No.N+1'}</button></footer>
 </dialog>}
 {aboutOpen&&<AboutDialog en={en} onClose={()=>setAboutOpen(false)}/>}</>;
}
