import test from 'node:test';
import assert from 'node:assert/strict';
import {duration,operationsPath,percent} from '../src/apps/workforce/workModel.ts';

test('listing and export share filters; only the listing is paginated',()=>{
 const filters={q:'月报 & x',status:'completed',employee:'',department_id:'d1',job_id:'j1',url:'https://evil.invalid'};
 const list=new URL(operationsPath(filters,50),'http://local');
 const file=new URL(operationsPath(filters),'http://local');
 assert.equal(list.pathname,'/work-operations');
 assert.equal(file.pathname,'/work-operations/export');
 assert.deepEqual(Object.fromEntries(file.searchParams),{q:'月报 & x',status:'completed',department_id:'d1',job_id:'j1'});
 assert.deepEqual(Object.fromEntries(list.searchParams),{...Object.fromEntries(file.searchParams),offset:'50'});
 assert.equal(operationsPath({},0),'/work-operations');
 assert.equal(operationsPath({}),'/work-operations/export');
});

test('attention reaches the listing, its pages and the export only when checked',()=>{
 assert.equal(operationsPath({attention:'true'},0),'/work-operations?attention=true');
 assert.equal(operationsPath({attention:'true'},50),'/work-operations?attention=true&offset=50');
 assert.equal(operationsPath({attention:'true'}),'/work-operations/export?attention=true');
 assert.equal(operationsPath({q:'x'}),'/work-operations/export?q=x');
});

test('missing facts stay distinct from zero',()=>{
 assert.equal(percent(null),'—');
 assert.equal(percent(0),'0%');
 assert.equal(percent(1/3),'33.3%');
 assert.equal(duration(null,false),'未知');
 assert.equal(duration(null,true),'Unknown');
 assert.equal(duration(0,true),'0 s');
 assert.equal(duration(90,false),'1.5 分钟');
 assert.equal(duration(7200,true),'2 h');
});
