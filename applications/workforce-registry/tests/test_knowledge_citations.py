import json
import unittest
import test_knowledge as knowledge
import test_work_api as work
from dios_sdk import WorkloadError

class CitationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=work.WorkApiTests.asyncSetUp
    asyncTearDown=work.WorkApiTests.asyncTearDown
    req=work.WorkApiTests.req
    create=work.WorkApiTests.create
    action=work.WorkApiTests.action
    running=work.WorkApiTests.running
    setup_source=knowledge.KnowledgeTests.setup_source

    async def setup_receipt(self):
        self.binding=await self.setup_source();self.row=await self.running()
        self.item=dict(source_id='source',source_revision=1,object_ref=dict(kind='file',id='document',version=1),provenance=dict(locator='line 1'),descriptor=dict(digest='abc'))
        self.call=dict(id='call1',run_id=self.row['run_id'],attempt_id='attempt1',session_id='session1',state='succeeded',permission=dict(action='knowledge.search'),result_object_ref=dict(kind='artifact',id='receipt1',version=1))
        async def calls(run):return dict(items=[self.call],at_limit=False)
        async def detail(run,id):return self.call
        async def blob(*args):return json.dumps(dict(content=[dict(type='text',text=json.dumps(dict(contract='dios.knowledge/v1',items=[self.item])))] )).encode()
        async def source(id):
            if self.denied:raise WorkloadError('OBJECT_ACCESS_DENIED')
            return dict(revision=self.revision,object_ref=self.item['object_ref'])
        self.revision=1
        self.runtime.tools=calls;self.runtime.tool=detail;self.runtime.download_object=blob;self.runtime.knowledge_source=source
        return '/work-items/'+self.row['id']+'/knowledge'

    async def test_indexed_receipt_rechecks_original_and_rejects_wrong_generation(self):
        import hashlib
        url=await self.setup_receipt()
        raw="🔎 手册\n周三归档".encode()
        sha="sha256:"+hashlib.sha256(raw).hexdigest()
        position=dict(type="TextPositionSelector",start=5,end=9)
        self.item.update(snapshot_id=sha,descriptor=dict(digest=sha),generation_id="g1",
                         passages=[dict(text="周三归档",selector=position)])
        self.call["arguments"]=dict(sources=[dict(self.item)])
        async def blob(kind,id,version):
            if kind=="file":return raw
            doc=dict(contract="dios.knowledge/v2",receipt_id="call1",read_mode="indexed",items=[self.item])
            return json.dumps(dict(content=[dict(type="text",text=json.dumps(doc))])).encode()
        self.runtime.download_object=blob
        self.item['generation_id']='other'
        await self.req('POST',url+'/refresh',{},status=409)
        self.item['generation_id']='g1'
        position['start']=4
        await self.req('POST',url+'/refresh',{},status=409)
        position['start']=5
        await self.req('POST',url+'/refresh',{})
        self.call['arguments']=dict(read_mode='indexed')
        async def get(run):
            return dict(id=run,sample=dict(knowledge_sources=[scope]))
        self.runtime.get=get
        scope=dict(self.item,generation_id='different')
        await self.req('POST',url+'/refresh',{},status=409)
        scope['generation_id']='g1'
        await self.req('POST',url+'/refresh',{})
        item=(await self.req('GET',url))['items'][0]
        self.assertEqual(item['excerpts'],['周三归档'])
        self.denied=True
        self.assertNotIn('excerpts',(await self.req('GET',url))['items'][0])

    async def test_persist_idempotency_and_current_access(self):
        url=await self.setup_receipt()
        for _ in range(2):self.assertEqual((await self.req('POST',url+'/refresh',{}))['recorded'],1)
        rows=(await self.req('GET',url,who='reader'))['items'];self.assertEqual(len(rows),1);self.assertEqual(rows[0]['state'],'available')
        self.assertEqual(rows[0]['session_id'],'session1');self.assertNotIn('text',rows[0])
        self.revision=2;self.assertEqual((await self.req('GET',url))['items'][0]['state'],'source_updated')
        self.denied=True;row=(await self.req('GET',url))['items'][0];self.assertEqual(row['state'],'unavailable');self.assertNotIn('provenance',row)
        await self.req('GET',url,who='scoped',status=403)
        await self.req('POST',url+'/refresh',{},who='reader',status=403)

    async def test_missing_receipt_and_invalid_result_never_persist(self):
        url=await self.setup_receipt();self.call['result_object_ref']=None
        await self.req('POST',url+'/refresh',{},status=409)
        self.call['result_object_ref']=dict(kind='artifact',id='receipt1',version=1)
        async def malformed(*args):return b'bad json'
        self.runtime.download_object=malformed
        await self.req('POST',url+'/refresh',{},status=409)
        self.assertEqual((await self.req('GET',url))['items'],[])

    async def test_round_history_and_disabled_binding(self):
        url=await self.setup_receipt();await self.req('POST',url+'/refresh',{})
        self.runtime.state='failed';row=await self.action(self.row,'refresh');row=await self.action(row,'retry',key='retry',goal='retry');row=await self.action(row,'dispatch')
        self.call=dict(self.call,id='call2',run_id=row['run_id'],attempt_id='attempt2')
        await self.req('POST',url+'/refresh',{})
        self.assertEqual([x['round_number'] for x in (await self.req('GET',url))['items']],[1,2])
        await self.req('PUT','/knowledge/'+self.binding['id'],dict(self.body,expected_version=1,enabled=False))
        self.assertTrue(all(x['state']=='unavailable' for x in (await self.req('GET',url))['items']))

    async def test_binding_changed_during_receipt_read_is_rejected(self):
        url=await self.setup_receipt();download=self.runtime.download_object
        async def changed(*args):
            value=await download(*args)
            await self.req('PUT','/knowledge/'+self.binding['id'],dict(self.body,expected_version=1,enabled=False))
            return value
        self.runtime.download_object=changed
        await self.req('POST',url+'/refresh',{},status=409)
        self.assertEqual((await self.req('GET',url))['items'],[])

    async def test_owned_document_new_version_keeps_original_work_citation(self):
        import base64,hashlib
        from dios_workforce.registry import Registry
        url=await self.setup_receipt();await self.req('POST',url+'/refresh',{})
        r=Registry(self.path/'state')
        with r.db:r.db.execute('UPDATE non1_document_state SET owned=1 WHERE id=?',(self.binding['id'],))
        r.close()
        async def publish(data,**kwargs):return dict(ref=dict(kind='file',id='document',version=2),descriptor=dict(digest='sha256:'+hashlib.sha256(data).hexdigest(),size=len(data)))
        self.runtime.publish_file=publish
        newer=await self.req('POST','/knowledge/uploads',dict(name='new.txt',space_id=self.space['id'],employee_id='employee',expected_version=2,document_id=self.binding['id'],document_version=1,idempotency_key='new-file',content_base64=base64.b64encode(b'new').decode()))
        citation=(await self.req('GET',url))['items'][0]
        self.assertEqual(citation['state'],'available');self.assertEqual(citation['object_ref']['version'],1)
        await self.req('POST','/knowledge/'+newer['id']+'/lifecycle',dict(expected_version=newer['version'],action='archive'))
        self.assertEqual((await self.req('GET',url))['items'][0]['state'],'unavailable')
