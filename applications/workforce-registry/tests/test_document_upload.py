import base64
import hashlib
import unittest
import test_work_api as fixtures

class UploadTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.WorkApiTests.asyncSetUp
    asyncTearDown=fixtures.WorkApiTests.asyncTearDown
    req=fixtures.WorkApiTests.req
    async def setup_upload(self):
        self.calls=[]
        async def publish(data,**kwargs):
            self.calls.append(kwargs)
            return dict(ref=dict(kind='file',id='uploaded',version=1),descriptor=dict(digest='sha256:'+hashlib.sha256(data).hexdigest(),size=len(data)))
        self.runtime.publish_file=publish
        space=await self.req('POST','/spaces',dict(name='upload space',department_id=self.dep))
        self.payload=dict(name='sample.txt',space_id=space['id'],employee_id='employee',expected_version=1,idempotency_key='upload',content_base64=base64.b64encode('中文'.encode()).decode(),media_type='text/plain')
    async def test_upload_and_replay_have_one_link_and_no_search_claim(self):
        await self.setup_upload()
        first=await self.req('POST','/knowledge/uploads',self.payload)
        self.assertEqual(first['observation'],'uploaded');self.assertEqual(first['source_id'],'')
        self.assertEqual(await self.req('POST','/knowledge/uploads',self.payload),first)
        self.assertEqual(len(self.calls),1)
        space=await self.req('GET','/spaces/'+self.payload['space_id']);self.assertEqual(len(space['links']),1)
        await self.req('POST','/knowledge/'+first['id']+'/search',dict(query='text'),status=409)
        await self.req('POST','/knowledge/uploads',dict(self.payload,name='changed'),status=409)
        renamed=await self.req('PUT','/knowledge/'+first['id'],dict(name='renamed',space_id=first['space_id'],link_id=first['link_id'],source_id='',expected_version=1,enabled=True))
        self.assertEqual(renamed['name'],'renamed');self.assertEqual(renamed['source_id'],'')
    async def test_no_publication_for_reader_wrong_department_or_invalid_content(self):
        await self.setup_upload()
        await self.req('POST','/knowledge/uploads',self.payload,who='reader',status=403)
        await self.req('POST','/knowledge/uploads',self.payload,who='scoped',status=403)
        await self.req('POST','/knowledge/uploads',dict(self.payload,content_base64='?'),status=409)
        self.assertEqual(self.calls,[])
    async def test_lost_receipt_retry_reuses_remote_key(self):
        await self.setup_upload();original=self.runtime.publish_file;seen=[]
        async def retry(data,**kwargs):
            seen.append(kwargs['idempotency_key'])
            if len(seen)==1:raise TimeoutError()
            return await original(data,**kwargs)
        self.runtime.publish_file=retry
        await self.req('POST','/knowledge/uploads',self.payload,status=503)
        await self.req('POST','/knowledge/uploads',self.payload)
        self.assertEqual(seen[0],seen[1])
