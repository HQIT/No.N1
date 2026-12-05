import {useState, type ReactNode} from 'react';
import Chevron from '../../components/Chevron';
import {sections,navigationGroups} from './routes';

function NavigationGroup({group,section,en,children}:{group:typeof navigationGroups[number];section:string;en:boolean;children:ReactNode}){
 const active=group.pages.has(section);
 const [collapsedAt,setCollapsedAt]=useState<string|null>(null);
 const [expanded,setExpanded]=useState(false);
 const open=active?collapsedAt!==section:expanded;
 return <div className="navigation-group"><button type="button" className={active?'current-group':''} aria-expanded={open} aria-controls={`${group.id}-navigation`} onClick={()=>{if(active)setCollapsedAt(open?section:null);else setExpanded(!open);}}>{en?group.en:group.zh}<Chevron open={open}/></button><div id={`${group.id}-navigation`} className="navigation-children" hidden={!open}>{children}</div></div>;
}
export default function Navigation({section,en,follow,manageAccess=false}:{manageAccess?:boolean;section:string;en:boolean;follow:(event:React.MouseEvent<HTMLAnchorElement>,path:string)=>void}){
 const [mobileOpen,setMobileOpen]=useState(false);
 function link(item:typeof sections[number]){return <a key={item.id} className={section===item.id?'active':''} aria-current={section===item.id?'page':undefined} href={item.path} onClick={e=>{follow(e,item.path);if(!e.metaKey&&!e.ctrlKey)setMobileOpen(false);}}>{en?item.en:item.zh}{!item.live&&<small>{en?'Not available':'未开放'}</small>}</a>;}
 return <><button type="button" className="mobile-navigation-toggle" aria-controls="main-navigation" aria-expanded={mobileOpen} onClick={()=>setMobileOpen(!mobileOpen)}>{en?'Navigation':'导航'} · {sections.find(x=>x.id===section)?.[en?'en':'zh']} <Chevron open={mobileOpen}/></button><nav id="main-navigation" className={mobileOpen?'mobile-open':''} aria-label={en?'Main navigation':'主导航'}>{sections.filter(item=>item.id!=="authorization"||manageAccess).map(item=>{
  const group=navigationGroups.find(g=>g.pages.has(item.id));
  if(!group)return link(item);
  if(sections.find(s=>group.pages.has(s.id))?.id!==item.id)return null;
  return <NavigationGroup key={group.id} group={group} section={section} en={en}>{sections.filter(s=>group.pages.has(s.id)&&(s.id!=="authorization"||manageAccess)).map(link)}</NavigationGroup>;
 })}</nav></>;
}
