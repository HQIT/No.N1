import {useId, useRef, type ReactNode} from 'react';
type Tab={id:string;label:string};
export default function DetailTabs({tabs,value,onChange,children,label}:{tabs:Tab[];value:string;onChange:(id:string)=>void;children:ReactNode;label:string}){
 const id=useId();const buttons=useRef<(HTMLButtonElement|null)[]>([]);
 return <><div className="detail-tabs" role="tablist" aria-label={label}>{tabs.map((tab,i)=><button key={tab.id} ref={el=>{buttons.current[i]=el;}} id={`${id}-${tab.id}`} type="button" role="tab" aria-selected={value===tab.id} aria-controls={`${id}-panel`} tabIndex={value===tab.id?0:-1} onClick={()=>onChange(tab.id)} onKeyDown={e=>{let next=i;if(e.key==='ArrowRight')next=(i+1)%tabs.length;else if(e.key==='ArrowLeft')next=(i+tabs.length-1)%tabs.length;else if(e.key==='Home')next=0;else if(e.key==='End')next=tabs.length-1;else return;e.preventDefault();buttons.current[next]?.focus();onChange(tabs[next].id);}}>{tab.label}</button>)}</div><section id={`${id}-panel`} role="tabpanel" tabIndex={0} aria-labelledby={`${id}-${value}`}>{children}</section></>;
}
