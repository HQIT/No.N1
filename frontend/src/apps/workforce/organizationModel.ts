export type Department = {deleted_at?:string|null;id:string;name:string;parent_id:string|null;leader_id:string|null;active:number;version:number};
export type Member = {deleted_at?:string|null;id:string;name:string;department_id:string;active:number;version:number};
export function descendants(departments:Department[],id:string):Set<string> {
  const result=new Set([id]);let changed=true;
  while(changed){changed=false;for(const d of departments)if(d.parent_id&&result.has(d.parent_id)&&!result.has(d.id)){result.add(d.id);changed=true;}}
  return result;
}
export function departmentPath(departments:Department[],id:string):Department[] {
  const result:Department[]=[];const seen=new Set<string>();let current=departments.find(x=>x.id===id);
  while(current&&!seen.has(current.id)){seen.add(current.id);result.unshift(current);current=departments.find(x=>x.id===current?.parent_id);}
  return result;
}
export function visibleMembers(members:Member[],departments:Department[],selected:string,children:boolean,query:string,state:string) {
  const scope=selected?(children?descendants(departments,selected):new Set([selected])):null;
  const q=query.trim().toLocaleLowerCase();
  return members.filter(m=>(!scope||scope.has(m.department_id))&&(!q||m.name.toLocaleLowerCase().includes(q))&&(state==='all'||Boolean(m.active)===(state==='active')));
}
