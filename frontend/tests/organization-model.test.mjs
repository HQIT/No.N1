import test from 'node:test';
import assert from 'node:assert/strict';
import {descendants,departmentPath,visibleMembers} from '../src/apps/workforce/organizationModel.ts';
const departments=[{id:'a',name:'Root',parent_id:null},{id:'b',name:'Child',parent_id:'a'},{id:'c',name:'Other',parent_id:null}];
const members=[{id:'1',name:'Alice',department_id:'a',active:1},{id:'2',name:'Bob',department_id:'b',active:1},{id:'3',name:'BOB former',department_id:'b',active:0},{id:'4',name:'Alice other',department_id:'c',active:1}];
test('department selection respects direct and subtree scope',()=>{
 assert.deepEqual(visibleMembers(members,departments,'a',false,'','active').map(x=>x.id),['1']);
 assert.deepEqual(visibleMembers(members,departments,'a',true,'','active').map(x=>x.id),['1','2']);
 assert.deepEqual(visibleMembers(members,departments,'',true,'','active').map(x=>x.id),['1','2','4']);
});
test('search and employment status intersect with department scope',()=>{
 assert.deepEqual(visibleMembers(members,departments,'a',true,' bob ','inactive').map(x=>x.id),['3']);
 assert.deepEqual(visibleMembers(members,departments,'a',true,'bob','all').map(x=>x.id),['2','3']);
});
test('paths and move exclusions terminate for a malformed cycle',()=>{
 assert.deepEqual(departmentPath(departments,'b').map(x=>x.id),['a','b']);
 assert.deepEqual([...descendants(departments,'a')],['a','b']);
 const cycle=[{id:'a',parent_id:'b'},{id:'b',parent_id:'a'}];
 assert.equal(descendants(cycle,'a').size,2);assert.equal(departmentPath(cycle,'a').length,2);
});
test('multiple affiliations match either department without duplicate people',()=>{
 const shared=[{id:'1',name:'Shared',department_id:'a',memberships:[{department_id:'a'},{department_id:'b'}],active:1}];
 assert.equal(visibleMembers(shared,departments,'a',true,'','active').length,1);
 assert.equal(visibleMembers(shared,departments,'b',false,'','active').length,1);
 assert.equal(visibleMembers(shared,departments,'',false,'','active').length,1);
 assert.equal(visibleMembers(shared,departments,'c',false,'','active').length,0);
});
