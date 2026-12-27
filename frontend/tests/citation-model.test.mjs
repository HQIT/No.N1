import test from 'node:test';
import assert from 'node:assert/strict';
import {citationBlocks,groupCitations} from '../src/apps/workforce/citationModel.ts';

const base={round_number:1,invocation_id:'a',source_id:'s',state:'available',source_revision:1,snapshot_id:'sha256:1',selectors:[{type:'TextPositionSelector',start:0,end:4}],excerpts:['text'],provenance:{locator:'doc'},object_ref:{kind:'document',id:'d',version:1}};

test('identical citations group across invocations and keep every ID',()=>{
  const groups=groupCitations([base,{...base,invocation_id:'b'},{...base,invocation_id:'b'}]);
  assert.equal(groups.length,1);
  assert.deepEqual(groups[0].invocations,['a','b']);
});

test('any differing identity field stays separate',()=>{
  for(const change of [
    {round_number:2},{source_id:'other'},{source_revision:2},{object_ref:{...base.object_ref,version:2}},
    {snapshot_id:'sha256:2'},{state:'source_updated'},{excerpts:['else']},{provenance:{locator:'other'}},
    {selectors:[{...base.selectors[0],start:10,end:14}]},
  ])assert.equal(groupCitations([base,{...base,invocation_id:'b',...change}]).length,2,JSON.stringify(change));
});

test('records without verifiable location are not merged',()=>{
  const hidden={round_number:1,source_id:'s',state:'unavailable'};
  assert.equal(groupCitations([{...hidden,invocation_id:'a'},{...hidden,invocation_id:'b'}]).length,2);
  const legacy={...base,selectors:undefined,snapshot_id:undefined,excerpts:undefined};
  assert.equal(groupCitations([legacy,{...legacy,invocation_id:'b'}]).length,2);
});

// 国家统计局，2024年12月份社会消费品零售总额主要数据（2025-01-17）。
test('overlapping retrievals show the original rows once, in source order and in the current round',()=>{
  const excerpts=['化妆品类  345  0.8  4357  -1.1','日用品类  738  6.3  8091  3.0'];
  const selectors=[[77,103],[104,129]].map(([start,end])=>({type:'TextPositionSelector',start,end}));
  const both={...base,selectors,excerpts};
  const last={...base,invocation_id:'b',selectors:selectors.slice(1),excerpts:excerpts.slice(1)};
  const rows=[last,both,{...both,round_number:2}];
  assert.deepEqual(citationBlocks(rows,1).map(b=>b.lines),[excerpts]);
  assert.equal(citationBlocks(rows).length,2);
  for(const change of [{snapshot_id:'other'},{source_revision:2},{selectors:undefined},{state:'source_updated'}])
    assert.equal(citationBlocks([both,{...last,...change}]).length,2);
});
