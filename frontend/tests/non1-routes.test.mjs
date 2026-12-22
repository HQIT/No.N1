import test from "node:test";
import assert from "node:assert/strict";
import {resolveRoute,sectionFor,sections,employeePages,workPages} from "../src/apps/workforce/routes.ts";
test("canonical paths do not encode roles or the supporting runtime",()=>{
  for(const page of sections){assert.equal(sectionFor(page.path),page);assert.deepEqual(resolveRoute(page.path),{path:page.path,replace:false});}
  assert.equal(new Set(sections.map(x=>x.path)).size,sections.length);
});
test("legacy fragments map only through the explicit alias table",()=>{
  for(const role of ['employee','supervisor','admin'])assert.deepEqual(resolveRoute('/dios/',`#workbench/${role}/employees`),{path:'/employees',replace:true});
  assert.equal(resolveRoute('/dios/','#workforce/organization').path,'/organization');
  assert.equal(resolveRoute('/','#workbench/admin/overview').path,'/');
  assert.equal(resolveRoute('/dios/','#workbench/employee/spaces').path,'/workspaces');
  assert.equal(resolveRoute('/dios/','#workbench/employee/operations').path,'/governance');
  assert.equal(resolveRoute('/employees','#workbench/admin/organization').path,'/employees');
  assert.notEqual(resolveRoute('/dios/','#workforce/https://evil.invalid').path,'https://evil.invalid');
});
test("trailing slash normalizes; unknown resources are not employees",()=>{
  assert.deepEqual(resolveRoute('/organization/'),{path:'/organization',replace:true});
  assert.equal(sectionFor('/does-not-exist'),undefined);
  assert.equal(sectionFor('/employees/arbitrary-id'),undefined);
});

test("employee secondary pages have independent canonical links",()=>{
  assert.deepEqual(sections.filter(x=>employeePages.has(x.id)).map(x=>x.path),['/employees','/jobs','/job-templates']);
  assert.equal(sectionFor('/job-templates')?.id,'templates');
  assert.deepEqual(resolveRoute('/jobs/'),{path:'/jobs',replace:true});
});

test("work and execution queries have separate links while legacy work bookmarks remain valid",()=>{
  assert.deepEqual(sections.filter(x=>workPages.has(x.id)).map(x=>x.path),['/work','/executions']);
  assert.deepEqual(resolveRoute('/dios/','#workbench/employee/work'),{path:'/work',replace:true});
  assert.equal(sectionFor('/executions')?.id,'executions');
});

test("retired approvals entry resolves to work without creating a business HIL page",()=>{
  assert.equal(sections.some(x=>x.id==='approvals'),false);
  for(const path of ['/approvals','/approvals/'])assert.deepEqual(resolveRoute(path),{path:'/work',replace:true});
  for(const role of ['employee','supervisor','admin'])assert.deepEqual(resolveRoute('/dios/',`#workbench/${role}/approvals`),{path:'/work',replace:true});
  assert.deepEqual(resolveRoute('/','#workforce/approvals'),{path:'/work',replace:true});
  assert.equal(sectionFor('/studio')?.live,false);
  assert.equal(sectionFor('/governance')?.live,true);
});
