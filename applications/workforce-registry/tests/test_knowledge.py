import unittest
from dios_sdk import WorkloadError
import test_work_api as fixtures

class KnowledgeTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.WorkApiTests.asyncSetUp
    asyncTearDown=fixtures.WorkApiTests.asyncTearDown
    req=fixtures.WorkApiTests.req
    async def setup_source(self):
        self.denied=False;self.missing=False
        async def obj(*args):
            if self.denied:raise WorkloadError('OBJECT_ACCESS_DENIED')
            return {'descriptor':{}}
        async def caps():return {'contract':'dios.knowledge/v1'}
        async def search(query,limit=20):
            item=dict(source_id='source',source_revision=1,object_ref=dict(kind='file',id='document',version=1),provenance={'locator':'line 1'},text='evidence')
            other=dict(item,source_id='other',text='must not escape')
            return dict(contract='dios.knowledge/v1',provider='fixture',items=[other] if self.missing else [item,other])
        self.runtime.object_version=obj;self.runtime.knowledge_capabilities=caps;self.runtime.search_knowledge=search
        space=await self.req('POST','/spaces',dict(name='space',department_id=self.dep))
        space=await self.req('POST','/spaces/'+space['id']+'/links',dict(expected_version=1,kind='object',target_id='document',employee_id='employee',object_kind='file',object_version=1))
        self.space=space
        self.body=dict(name='source',space_id=space['id'],link_id=space['links'][0]['id'],source_id='source')
        return await self.req('POST','/knowledge',self.body)
    async def test_reader_search_and_scoped_filter(self):
        row=await self.setup_source();url='/knowledge/'+row['id']+'/search'
        out=await self.req('POST',url,{'query':'evidence'},who='reader');self.assertEqual(out['state'],'matched');self.assertEqual(len(out['items']),1)
        self.assertEqual((await self.req('GET','/knowledge',who='scoped'))['items'],[])
        await self.req('POST',url,{'query':'evidence'},who='scoped',status=403)
        await self.req('POST','/knowledge',self.body,who='reader',status=403)
    async def test_revoked_object_and_deleted_source_do_not_return_old_text(self):
        row=await self.setup_source();url='/knowledge/'+row['id']+'/search'
        self.denied=True;out=await self.req('POST',url,{'query':'evidence'},who='reader');self.assertEqual(out['state'],'unavailable');self.assertEqual(out['items'],[])
        self.denied=False;self.missing=True;out=await self.req('POST',url,{'query':'evidence'});self.assertEqual(out['state'],'no_match_in_provider_results');self.assertEqual(out['items'],[])
    async def test_binding_disable_conflict_and_unlink(self):
        row=await self.setup_source();url='/knowledge/'+row['id']
        await self.req('PUT',url,dict(self.body,expected_version=0),status=409)
        await self.req('PUT',url,dict(self.body,expected_version=1,enabled=False))
        await self.req('POST',url+'/search',{'query':'evidence'},status=409)
        await self.req('PUT',url,dict(self.body,expected_version=2,enabled=True))
        await self.req('POST','/spaces/'+self.space['id']+'/links/'+self.body['link_id']+'/remove',{'expected_version':2})
        await self.req('POST',url+'/search',{'query':'evidence'},status=409)
        await self.req('PUT',url,dict(self.body,expected_version=3,enabled=False))
    async def test_source_new_version_is_not_silently_accepted(self):
        row=await self.setup_source()
        async def updated(query,limit=20):return dict(contract='dios.knowledge/v1',items=[dict(source_id='source',object_ref=dict(kind='file',id='document',version=2),text='new')])
        self.runtime.search_knowledge=updated
        out=await self.req('POST','/knowledge/'+row['id']+'/search',{'query':'new'});self.assertEqual(out['items'],[])
    async def test_source_outage_keeps_failure_observation(self):
        row=await self.setup_source()
        async def offline():raise TimeoutError()
        self.runtime.knowledge_capabilities=offline
        out=await self.req('POST','/knowledge/'+row['id']+'/search',{'query':'evidence'});self.assertEqual(out['state'],'unavailable')
        saved=(await self.req('GET','/knowledge'))['items'][0];self.assertEqual(saved['observation'],'unavailable');self.assertTrue(saved['observed_at'])