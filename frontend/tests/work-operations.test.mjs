import test from 'node:test';
import assert from 'node:assert/strict';
import {duration,operationsPath,percent,settlementLabel,workEventLabel} from '../src/apps/workforce/workModel.ts';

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

test('settlement sources preserve zero, pending and exact monetary precision',()=>{
 const v={unit:'USD',basis:'provider_statement',amount:'0'};
 assert.equal(settlementLabel(v,false),'供应商账单 · 0 USD');
 assert.equal(settlementLabel({...v,amount:null},false),'待对账');
 assert.equal(settlementLabel({...v,basis:null},false),'已结算，来源未知 · 0 USD');
 assert.equal(settlementLabel({...v,basis:'operator_reconciliation',amount:'0.000001'},true),'Operator reconciliation · 0.000001 USD');
});

test('team events show the recorded operator and distinguish collection from a decision',()=>{
 assert.equal(workEventLabel('split',{actor:'admin'},false),'分派岗位工作 · admin');
 assert.equal(workEventLabel('group_collected',{actor:'lead'},false),'汇总成果 · lead');
 assert.equal(workEventLabel('group_collected',{children:[],evidence_digest:'hidden'},false),'汇总成果');
 assert.equal(workEventLabel('group_human_decision',{actor:'admin',decision:'accept'},false),'复核通过 · admin');
 assert.equal(workEventLabel('group_human_decision',{decision:'reject'},true),'Returned for revision');
 assert.equal(workEventLabel('group_human_decision',{},false),'人工复核');
});
