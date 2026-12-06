import unittest
from test_document_lifecycle import LifecycleTests

class ExternalSourceTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=LifecycleTests.asyncSetUp
    asyncTearDown=LifecycleTests.asyncTearDown
    req=LifecycleTests.req
    setup_document=LifecycleTests.setup_document
    async def setup_external(self):
        await self.setup_document()
        space=await self.req('POST','/spaces/'+self.space['id']+'/links',dict(expected_version=2,kind='object',target_id='external',title='reference',employee_id='employee',object_kind='file',object_version=7))
        self.external=await self.req('POST','/knowledge',dict(name='reference',space_id=self.space['id'],link_id=space['links'][-1]['id'],source_id='source'))
        self.url='/knowledge/'+self.external['id']+'/external-source'
        self.value=dict(expected_version=1,system='Customer DMS',record_id='DOC-7',revision='2026-A',maintenance_url='https://docs.example.org/doc/7')
    async def test_save_read_revision_and_source_untouched(self):
        await self.setup_external()
        saved=await self.req('PUT',self.url,self.value)
        self.assertEqual(saved['external']['record_id'],'DOC-7')
        self.assertEqual(saved['link_id'],self.external['link_id']);self.assertEqual(saved['source_id'],'source')
        items=(await self.req('GET','/knowledge',who='reader'))['items']
        self.assertEqual(next(x for x in items if x['id']==saved['id'])['external'],saved['external'])
        await self.req('PUT',self.url,self.value,status=409)
        self.assertEqual(len(self.calls),1)
    async def test_permissions_and_local_document_rejected(self):
        await self.setup_external()
        for who in ['reader','scoped']:
            await self.req('PUT',self.url,self.value,who=who,status=403)
        await self.req('PUT','/knowledge/'+self.doc['id']+'/external-source',self.value,status=409)
        await self.req('POST','/knowledge/'+self.external['id']+'/lifecycle',dict(expected_version=1,action='archive'))
        await self.req('PUT',self.url,dict(self.value,expected_version=2),status=409)
    async def test_unsafe_urls_rejected_and_optional_link(self):
        await self.setup_external()
        for url in ['javascript:alert(1)','data:text/html,test','//example.org','https://user:secret@example.org','https://example.org\\evil','https://example.org/\npath']:
            await self.req('PUT',self.url,dict(self.value,maintenance_url=url),status=422)
        saved=await self.req('PUT',self.url,dict(self.value,maintenance_url=''))
        self.assertEqual(saved['external']['maintenance_url'],'')
