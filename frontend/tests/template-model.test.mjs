import test from 'node:test';
import assert from 'node:assert/strict';
import {parseRequirements,referenceLines,changedFields} from '../src/apps/workforce/templateModel.ts';
test('version requirement input preserves ranges and rejects duplicate interfaces',()=>{
 assert.deepEqual(parseRequirements('e2ag-work >=1,<2\nprofile-precondition >=1,<2'),{'e2ag-work':'>=1,<2','profile-precondition':'>=1,<2'});
 assert.throws(()=>parseRequirements('e2ag-work >=1\ne2ag-work >=2'));
 assert.throws(()=>parseRequirements('missing-range'));
 assert.deepEqual(referenceLines(' docs:java \ndocs:java\ncap:review'),['docs:java','cap:review']);
});
test('configuration comparison reports changed fields without mutating snapshots',()=>{
 const old={name:'Java',audience:'Engineering',bindings:{review:{profile_id:'one'}}};
 const next={...old,audience:'Support'};
 assert.deepEqual(changedFields(next,old),['audience']);assert.equal(old.audience,'Engineering');
});
