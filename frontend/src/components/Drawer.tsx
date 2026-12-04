import {useEffect, useId, useRef, type ReactNode} from "react";
import "./drawer.css";

type Props = {title:string; children:ReactNode; footer:ReactNode; onClose:()=>void; closeLabel:string; busy?:boolean};
/** Native modal dialog supplies inert background and keyboard focus containment. */
export default function Drawer({title,children,footer,onClose,closeLabel,busy=false}:Props) {
  const ref=useRef<HTMLDialogElement>(null); const titleId=useId();
  useEffect(()=>{
    const dialog=ref.current!; const opener=document.activeElement;
    const previous=document.body.style.overflow;
    dialog.showModal();document.body.style.overflow="hidden";
    return ()=>{dialog.close();document.body.style.overflow=previous;if(opener instanceof HTMLElement&&opener.isConnected)opener.focus();};
  },[]);
  return <dialog ref={ref} className="non1-drawer" aria-labelledby={titleId} aria-modal="true" aria-busy={busy}
    onCancel={e=>{e.preventDefault();if(!busy)onClose();}}>
    <header className="non1-drawer-header"><h2 id={titleId}>{title}</h2><button type="button" aria-label={closeLabel} disabled={busy} onClick={onClose}>×</button></header>
    <div className="non1-drawer-body">{children}</div>
    <footer className="non1-drawer-footer">{footer}</footer>
  </dialog>;
}
