export type Citation={round_number:number;invocation_id:string;source_id:string;state:string;source_revision?:number;snapshot_id?:string;selectors?:{type:string;start:number;end:number}[];excerpts?:string[];provenance?:{locator?:string};object_ref?:{kind:string;id:string;version:number}};
export type CitationGroup={key:string;citation:Citation;invocations:string[]};

// Records without a verifiable version, snapshot and location stay separate.
function identity(x:Citation){
  const own=JSON.stringify([x.round_number,x.source_id,x.invocation_id]);
  if(x.source_revision==null||!x.object_ref||!x.snapshot_id||!x.selectors?.length||!x.excerpts?.length)return own;
  return JSON.stringify([x.round_number,x.source_id,x.source_revision,x.object_ref.kind,x.object_ref.id,x.object_ref.version,x.snapshot_id,x.state,x.provenance?.locator??null,x.selectors.map(s=>[s.type,s.start,s.end]),x.excerpts]);
}

export function groupCitations(items:Citation[]):CitationGroup[]{
  const groups=new Map<string,CitationGroup>();
  for(const citation of items){
    const key=identity(citation),group=groups.get(key);
    if(!group)groups.set(key,{key,citation,invocations:[citation.invocation_id]});
    else if(!group.invocations.includes(citation.invocation_id))group.invocations.push(citation.invocation_id);
  }
  return [...groups.values()];
}
