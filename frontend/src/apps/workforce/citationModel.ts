export type Citation={round_number:number;invocation_id:string;source_id:string;state:string;source_revision?:number;snapshot_id?:string;selectors?:{type:string;start:number;end:number}[];excerpts?:string[];provenance?:{locator?:string;namespace?:string;version?:string};object_ref?:{kind:string;id:string;version:number}};
export type CitationGroup={key:string;citation:Citation;invocations:string[]};

// Records without a verifiable version, snapshot and location stay separate.
function identity(x:Citation,sourceOnly=false){
  const own=JSON.stringify([x.round_number,x.source_id,x.invocation_id]);
  if(x.source_revision==null||!x.object_ref||!x.snapshot_id||!x.selectors?.length||!x.excerpts?.length)return own;
  return JSON.stringify([x.round_number,x.source_id,x.source_revision,x.object_ref.kind,x.object_ref.id,x.object_ref.version,x.snapshot_id,x.state,x.provenance?.locator,x.provenance?.namespace,x.provenance?.version,sourceOnly?null:[x.selectors.map(s=>[s.type,s.start,s.end]),x.excerpts]]);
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

// Search calls may return intersecting sets of passages from the same snapshot.
export function citationBlocks(items:Citation[],round?:number){
  const blocks=new Map<string,{key:string;citation:Citation;lines:Map<string,{start:number;text:string}>}>();
  for(const {key,citation:x} of groupCitations(items)){
    if(round!==undefined&&x.round_number!==round)continue;
    const located=x.selectors?.length===x.excerpts?.length&&x.selectors?.every(s=>
      s.type==='TextPositionSelector'&&Number.isInteger(s.start)&&Number.isInteger(s.end)&&s.start>=0&&s.end>s.start);
    const id=located?identity(x,true):key;
    const block=blocks.get(id)??{key:id,citation:x,lines:new Map()};
    x.excerpts?.forEach((text,i)=>{
      const pos=located?x.selectors?.[i]:undefined;
      block.lines.set(JSON.stringify([pos?.start??i,pos?.end,text]),{start:pos?.start??i,text});
    });
    blocks.set(id,block);
  }
  return Array.from(blocks.values(),({key,citation,lines})=>({
    key,citation,lines:[...lines.values()].sort((a,b)=>a.start-b.start).map(line=>line.text)
  }));
}
