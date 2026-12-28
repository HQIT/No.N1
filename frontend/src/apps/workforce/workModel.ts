export const states:Record<string,[string,string]>={draft:['待分派','Unassigned'],assigned:['已分派','Assigned'],dispatching:['提交待对账','Submission pending'],in_progress:['执行中','In progress'],awaiting_review:['待确认','Awaiting confirmation'],changes_requested:['需返工','Changes requested'],completed:['已完成','Completed'],execution_failed:['执行失败','Execution failed'],takeover_pending:['接管待确认','Takeover pending'],awaiting_human:['等待人工处理','Awaiting human'],unknown:['未知状态','Unknown state']};

// Only known filters reach the server; the export covers every page of the same filters.
export function operationsPath(filters:Record<string,string>,offset?:number){
 const query=new URLSearchParams();
 for(const key of ['q','status','employee','department_id','job_id','attention'])if(filters[key])query.set(key,filters[key]);
 if(offset)query.set('offset',String(offset));
 const path=offset===undefined?'/work-operations/export':'/work-operations';
 return path+(query.size?'?'+query:'');
}
export function percent(rate:number|null){return rate===null?'—':`${Math.round(rate*1000)/10}%`;}
export function duration(seconds:number|null,en:boolean){
 if(seconds===null)return en?'Unknown':'未知';
 const [value,unit]=seconds<60?[seconds,en?'s':'秒']:seconds<3600?[seconds/60,en?'min':'分钟']:[seconds/3600,en?'h':'小时'];
 return `${Math.round(value*10)/10} ${unit}`;
}

export type Settlement={amount:string|null;unit:string;basis:string|null;attempt_id:string};
export function settlementLabel(v:Settlement,en:boolean){
 if(v.amount===null)return en?'Pending reconciliation':'待对账';
 const label=v.basis==='provider_statement'?['供应商账单','Provider statement']:
  v.basis==='operator_reconciliation'?['人工对账','Operator reconciliation']:['已结算，来源未知','Settled, source unknown'];
 return label[en?1:0]+' · '+v.amount+' '+v.unit;
}

export function workEventLabel(kind:string,details:Record<string,unknown>,en:boolean){
 const t=(cn:string,english:string)=>en?english:cn;
 let label;
 switch(kind){
  case 'group_created':return t('创建汇总单','Team task created');
  case 'assigned_to_parent':return t('纳入多岗位协作','Added to team task');
  case 'split':label=t('分派岗位工作','Work assigned');break;
  case 'group_collected':label=t('汇总成果','Results collected');break;
  case 'group_human_decision':
   label=details.decision==='accept'?t('复核通过','Approved'):details.decision==='reject'?t('复核退回','Returned for revision'):t('人工复核','Manual review');
   break;
  default:return kind;
 }
 return typeof details.actor==='string'&&details.actor?label+' · '+details.actor:label;
}
