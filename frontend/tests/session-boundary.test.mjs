import test from 'node:test';
import assert from 'node:assert/strict';
import {checkSessionResponse} from '../src/apps/workforce/sessionBoundary.ts';

test('revocation ends the session but operation refusals do not',()=>{
 const reasons=[];
 const check=(status,code)=>checkSessionResponse(1,1,status,code,reason=>reasons.push(reason));
 for(const code of ['ADMIN_REQUIRED','ORGANIZATION_ADMIN_REQUIRED','ACCOUNT_ACCESS_DENIED','DEPARTMENT_ACCESS_DENIED','CSRF_REQUIRED']){
  check(403,code);
 }
 check(502,'NO_APPLICATION_ACCESS');
 assert.deepEqual(reasons,[]);
 assert.throws(()=>check(403,'NO_APPLICATION_ACCESS'),/NO_APPLICATION_ACCESS/);
 assert.throws(()=>check(401,'AUTHENTICATION_REQUIRED'),/SESSION_EXPIRED/);
 assert.deepEqual(reasons,['NO_APPLICATION_ACCESS','SESSION_EXPIRED']);
});

test('a late success or refusal cannot update a newer session',()=>{
 let generation=1;
 const check=(epoch,status,code)=>checkSessionResponse(epoch,generation,status,code,()=>generation++);
 assert.throws(()=>check(1,403,'NO_APPLICATION_ACCESS'),/NO_APPLICATION_ACCESS/);
 assert.throws(()=>check(1,200),/SESSION_EXPIRED/);
 assert.throws(()=>check(1,401),/SESSION_EXPIRED/);
 check(2,200);
 assert.equal(generation,2);
});
