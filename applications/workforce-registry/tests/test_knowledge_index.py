import unittest
from unittest.mock import AsyncMock

import test_document_upload as fixtures
import test_work_api


class IndexTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.UploadTests.asyncSetUp
    asyncTearDown = fixtures.UploadTests.asyncTearDown
    setup_upload = fixtures.UploadTests.setup_upload
    req = fixtures.UploadTests.req

    async def prepare(self):
        await self.setup_upload()
        row = await self.req('POST','/knowledge/uploads',self.payload)
        self.url = '/knowledge/'+row['id']+'/index'
        self.start = dict(expected_version=1)
        self.target = dict(source_id='docs', source_revision=1, object_ref=dict(kind='file',id='uploaded',version=1),
                           profile_ref=dict(id='index', version='digest'))
        self.job = dict(target=self.target, run_id='first', operation_id='first', version=1, observed_at=100, state='queued')
        self.runtime.knowledge_capabilities = AsyncMock(return_value=dict(operations=['search','index.submit','index.status']))
        self.runtime.knowledge_index_target = AsyncMock(return_value=dict(target=self.target,active_generation_id=None))
        self.submit = self.runtime.submit_knowledge_index = AsyncMock(return_value=self.job)
        self.observe = self.runtime.knowledge_index_status = AsyncMock(return_value=self.job)

    async def test_dispatch_uses_only_linked_published_sources(self):
        await self.prepare()
        space = '/spaces/'+self.payload['space_id']
        await self.req('POST', self.url, self.start)
        self.observe.return_value = dict(self.job, state='published', attempt_id='a', version=2,
            receipt=dict(invocation_id='i',generation_id='ok',verification_ref='proof',published_at=100))
        current = self.runtime.knowledge_index_target.return_value
        current['active_generation_id'] = 'ok'
        self.assertTrue((await self.req('GET',self.url))['searchable'])
        work = test_work_api.WorkApiTests
        unlinked = await work.action(self,await work.create(self),'assign',employee='employee')
        await work.action(self,unlinked,'dispatch')
        self.assertNotIn('input_payload',self.runtime.requests[-1])
        row = await work.action(self,await work.create(self,key='linked'),'assign',employee='employee')
        await self.req('POST',space+'/links',dict(kind='work',target_id=row['id'],
                       expected_version=(await self.req('GET',space))['version']))
        url = '/work-items/'+row['id']+'/dispatch'
        body = dict(expected_version=row['version'])
        await self.req('POST',url,body,who='scoped',status=403)
        current['active_generation_id'] = 'other'
        await self.req('POST',url,body,status=409)
        self.assertEqual(len(self.runtime.requests),1)
        current['active_generation_id'] = 'ok'
        profiles = await self.runtime.profiles()
        profiles[0].update(dynamic_inputs=True,input_ids=['first-item'])
        self.runtime.profiles = AsyncMock(return_value=profiles)
        self.runtime.inputs = AsyncMock(return_value=[dict(id='first-item',name='example',sha256='old')])
        self.runtime.fail = True
        await self.req('POST',url,body,status=503)
        await self.req('POST',url,body)
        first, retry = self.runtime.requests[-2:]
        self.assertEqual(first,retry)
        self.assertEqual(first['goal'],self.payload['goal'])
        self.assertEqual(first['input_payload'],dict(id='first-item',name='example',knowledge_sources=[
            dict(source_id='docs',source_revision=1,object_ref=self.target['object_ref'],generation_id='ok')]))

    async def test_manual_only_and_permission(self):
        await self.prepare()
        await self.req('GET', self.url)
        await self.req('POST', self.url, self.start, who='reader',status=403)
        await self.req('POST', self.url, self.start, who='scoped',status=403)
        self.runtime.knowledge_capabilities.return_value = {'operations':['search']}
        value = await self.req('POST', self.url, self.start)
        self.assertEqual(value['error'],'INDEX_UNAVAILABLE')
        self.submit.assert_not_called()

    async def test_lost_response_and_retry(self):
        await self.prepare()
        self.submit.side_effect = [TimeoutError(), self.job, dict(self.job,operation_id='retry',run_id='retry')]
        self.assertTrue((await self.req('POST',self.url,self.start))['pending'])
        self.assertEqual((await self.req('POST',self.url,self.start))['status']['state'],'queued')
        self.observe.side_effect = [TimeoutError(),dict(self.job,state='failed',failure=dict(stage='build',code='ERROR'),version=2)]
        stale = await self.req('GET',self.url)
        self.assertEqual((stale['error'],stale['status']['state']),('INDEX_OBSERVATION_STALE','queued'))
        retry = dict(self.start,previous_operation_id='first')
        await self.req('POST', self.url,retry,status=409)
        self.assertEqual((await self.req('GET',self.url))['status']['state'],'failed')
        self.assertEqual((await self.req('POST',self.url,retry))['status']['operation_id'],'retry')
        await self.req('POST',self.url,retry,status=409)
        keys = [call.kwargs['idempotency_key'] for call in self.submit.await_args_list]
        self.assertEqual(keys[0],keys[1])
        self.assertNotEqual(keys[1],keys[2])

    async def test_publication_requires_matching_active_receipt(self):
        await self.prepare()
        await self.req('POST', self.url, self.start)
        status = dict(self.job,state='published',attempt_id='a',version=2)
        self.observe.return_value = status
        await self.req('GET',self.url,status=409)
        status['receipt'] = dict(invocation_id='i', generation_id='ok', verification_ref='proof', published_at=100)
        self.assertFalse((await self.req('GET',self.url))['searchable'])
        self.runtime.knowledge_index_target.return_value['active_generation_id'] = 'ok'
        self.assertTrue((await self.req('GET',self.url))['searchable'])
        self.assertEqual((await self.req('GET','/knowledge'))['items'][0]['source_id'],'docs')
        self.runtime.search_knowledge = AsyncMock(return_value={'contract':'dios.knowledge/v1','items':[]})
        self.runtime.object_version = AsyncMock()
        await self.req('POST',self.url[:-6]+'/search',dict(query='text'))
        self.runtime.knowledge_index_target.return_value['active_generation_id'] = 'other'
        await self.req('POST',self.url[:-6]+'/search',dict(query='text'),status=409)
        self.runtime.knowledge_index_target.return_value['active_generation_id'] = 'ok'
        self.submit.return_value = dict(self.job,operation_id='again',run_id='again')
        self.assertTrue((await self.req('POST',self.url,dict(self.start,previous_operation_id='first')))['searchable'])

    async def test_late_response_after_archive(self):
        await self.prepare()
        async def archive(*args, **kwargs):
            await self.req('POST',self.url[:-6]+'/lifecycle',dict(action='archive',expected_version=1))
            return self.job
        self.submit.side_effect = archive
        await self.req('POST', self.url, self.start, status=409)
        await self.req('GET',self.url,status=409)
