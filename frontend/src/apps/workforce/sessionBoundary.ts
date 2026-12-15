// A refusal on one resource does not revoke access to the whole application.
export function checkSessionResponse(epoch:number,current:number,status:number,code:unknown,end:(reason:string)=>void){
 if(epoch!==current)throw new Error('SESSION_EXPIRED');
 const reason=status===401?'SESSION_EXPIRED':status===403&&code==='NO_APPLICATION_ACCESS'?'NO_APPLICATION_ACCESS':null;
 if(reason){
  end(reason);
  throw new Error(reason);
 }
}
