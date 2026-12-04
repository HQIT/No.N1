export default function Chevron({open=false}:{open?:boolean}) {
  return <svg className="disclosure-chevron" data-open={open} width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true" focusable="false"><path d="m6 4 4 4-4 4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/></svg>;
}
