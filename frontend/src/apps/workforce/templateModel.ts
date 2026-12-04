export type Binding={profile_id:string;profile_digest:string;requires:Record<string,string>};
export type TemplateDefinition={name:string;role:string;responsibilities:string;audience:string;owner?:string|null;job_id?:string|null;capability_refs:string[];knowledge_refs:string[];bindings:Record<string,Binding>};
export function parseRequirements(text:string):Record<string,string>{
 const result:Record<string,string>={};
 for(const line of text.split('\n').map(x=>x.trim()).filter(Boolean)){
  const match=line.match(/^([A-Za-z0-9][A-Za-z0-9:._/-]*)\s+(.+)$/);
  if(!match||Object.hasOwn(result,match[1]))throw Error('INVALID_REQUIREMENTS');
  result[match[1]]=match[2];
 }
 return result;
}
export function referenceLines(text:string){return [...new Set(text.split('\n').map(x=>x.trim()).filter(Boolean))];}
export function changedFields(current:TemplateDefinition,previous?:TemplateDefinition){return Object.keys(current).filter(k=>!previous||JSON.stringify(current[k as keyof TemplateDefinition]??null)!==JSON.stringify(previous[k as keyof TemplateDefinition]??null));}
