import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import test_knowledge as knowledge
import test_work_api as work
from dios_sdk import WorkloadError
from dios_workforce.cli import Client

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
        # A version-checking download replaces the separate metadata call.
        checks=[]
        version=self.runtime.object_version
        async def counted(*args):
            checks.append(args)
            return await version(*args)
        self.runtime.object_version=counted
        async def verified_blob(*args):
            await self.runtime.object_version(*args)
            return await blob(*args)
        self.runtime.download_checks_version=True
        self.runtime.download_object=verified_blob
        self.assertEqual((await self.req('GET',url))['items'][0]['excerpts'],['周三归档'])
        self.assertEqual(checks,[('file','document',1)])
        original,raw=raw,b'changed'
        self.assertEqual((await self.req('GET',url))['items'][0]['state'],'unavailable')
        raw=original
        self.denied=True
        self.assertNotIn('excerpts',(await self.req('GET',url))['items'][0])

    async def test_sdk_excerpts_replace_download_without_fallback(self):
        url=await self.setup_receipt()
        sha='sha256:'+'a'*64
        position=dict(type='TextPositionSelector',start=5,end=9)
        self.item.update(snapshot_id=sha,descriptor=dict(digest=sha),passages=[dict(text='周三归档',selector=position)])
        downloads=[];calls=[];texts=['其他内容'];error=None;hook=None
        async def blob(kind,id,version):
            downloads.append(kind)
            doc=dict(contract='dios.knowledge/v2',receipt_id='call1',read_mode='direct',items=[self.item])
            return json.dumps(dict(content=[dict(type='text',text=json.dumps(doc))])).encode()
        async def read(*args):
            calls.append(args)
            if hook:await hook()
            if error:raise error
            return texts
        self.runtime.download_object=blob;self.runtime.knowledge_excerpts=read
        await self.req('POST',url+'/refresh',{},status=409)
        texts=['周三归档']
        await self.req('POST',url+'/refresh',{})
        self.assertEqual(calls[-1],(self.item['object_ref'],sha,[position]))
        self.assertEqual((await self.req('GET',url))['items'][0]['excerpts'],texts)
        self.revision=2;self.assertEqual((await self.req('GET',url))['items'][0]['state'],'source_updated')
        self.revision=1;error=WorkloadError('OBJECT_ACCESS_DENIED')
        self.assertEqual((await self.req('GET',url))['items'][0]['state'],'unavailable')
        await self.req('POST',url+'/refresh',{},status=502)
        error=None;count=len(calls)
        self.item['descriptor']=dict(digest='sha256:'+'b'*64)
        await self.req('POST',url+'/refresh',{},status=409)
        self.item['descriptor']=dict(digest=sha);position['start']=9
        await self.req('POST',url+'/refresh',{},status=409)
        self.assertEqual(len(calls),count)
        async def disable():
            await self.req('PUT','/knowledge/'+self.binding['id'],dict(self.body,expected_version=1,enabled=False))
        hook=disable
        await self.req('GET',url,status=409)
        self.assertNotIn('file',downloads)

    async def test_client_exposes_excerpts_only_when_sdk_supports_them(self):
        config=dict(base_url='http://test',token_file='unused')
        read=Mock(return_value=['text'])
        for sdk in (SimpleNamespace(),SimpleNamespace(knowledge_excerpts=read)):
            with patch('dios_workforce.cli.load',return_value=b'test'),patch('dios_workforce.cli.TaskClient',return_value=sdk):
                client=Client(config)
            self.assertEqual(hasattr(client,'knowledge_excerpts'),hasattr(sdk,'knowledge_excerpts'))
        self.assertEqual(await client.knowledge_excerpts({},'sha',[]),['text'])
        read.assert_called_once_with({},'sha',[])

    async def test_persist_idempotency_and_current_access(self):
        url=await self.setup_receipt()
        for _ in range(2):self.assertEqual((await self.req('POST',url+'/refresh',{}))['recorded'],1)
        rows=(await self.req('GET',url,who='reader'))['items'];self.assertEqual(len(rows),1);self.assertEqual(rows[0]['state'],'available')
        self.assertEqual(rows[0]['session_id'],'session1');self.assertNotIn('text',rows[0])
        self.revision=2;self.assertEqual((await self.req('GET',url))['items'][0]['state'],'source_updated')
        self.denied=True;row=(await self.req('GET',url))['items'][0];self.assertEqual(row['state'],'unavailable');self.assertNotIn('provenance',row)
        await self.req('GET',url,who='scoped',status=403)
        await self.req('POST',url+'/refresh',{},who='reader',status=403)

    async def test_history_shares_identical_reads_and_isolates_sources(self):
        url=await self.setup_receipt()
        space=await self.req('POST','/spaces/'+self.space['id']+'/links',dict(expected_version=self.space['version'],kind='object',target_id='document2',employee_id='employee',object_kind='file',object_version=1))
        link=next(x['id'] for x in space['links'] if x['target_id']=='document2')
        await self.req('POST','/knowledge',dict(self.body,name='source2',link_id=link,source_id='source2'))
        items=[self.item,dict(self.item,source_id='source2',object_ref=dict(kind='file',id='document2',version=1))]
        calls={id:dict(self.call,id=id,attempt_id='attempt-'+id,result_object_ref=dict(kind='artifact',id='receipt-'+id,version=1)) for id in ('call1','call2','call3')}
        async def tools(run):return dict(items=list(calls.values()),at_limit=False)
        async def tool(run,id):return calls[id]
        async def blob(*args):return json.dumps(dict(content=[dict(type='text',text=json.dumps(dict(contract='dios.knowledge/v1',items=items)))])).encode()
        self.runtime.tools=tools;self.runtime.tool=tool;self.runtime.download_object=blob
        self.assertEqual((await self.req('POST',url+'/refresh',{}))['recorded'],6)
        reads=[];active=peak=0;denied=False
        async def source(id):
            nonlocal active,peak
            reads.append(id);active+=1;peak=max(peak,active)
            await asyncio.sleep(0.01);active-=1
            if denied and id=='source2':raise WorkloadError('OBJECT_ACCESS_DENIED')
            return dict(revision=1,object_ref=next(x['object_ref'] for x in items if x['source_id']==id))
        self.runtime.knowledge_source=source
        rows=(await self.req('GET',url))['items']
        expected=[(call,id) for call in calls for id in ('source','source2')]
        self.assertEqual([(x['invocation_id'],x['source_id']) for x in rows],expected)
        self.assertEqual([x['attempt_id'] for x in rows],['attempt-'+call for call,_ in expected])
        self.assertTrue(all(x['state']=='available' for x in rows))
        self.assertEqual(sorted(reads),['source','source2']);self.assertEqual(peak,2)
        denied=True;rows=(await self.req('GET',url))['items']
        self.assertEqual([x['state'] for x in rows],['available','unavailable']*3)
        self.assertEqual(len(reads),4)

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
