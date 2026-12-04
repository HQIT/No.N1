export default function EmptyState({title,description}:{title:string;description:string}) {
  return <section className="non1-empty wb-card"><div className="empty-symbol" aria-hidden="true"><svg width="24" height="24" viewBox="0 0 24 24" fill="none"><rect x="4" y="3" width="16" height="18" rx="3" stroke="currentColor" strokeWidth="1.5"/><path d="M8 8h8M8 12h8M8 16h4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/></svg></div><div><h2>{title}</h2><p>{description}</p></div></section>;
}
