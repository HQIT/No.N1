import asyncio
import base64
from contextlib import redirect_stdout
import hashlib
import io
import json
import unittest
from unittest.mock import patch
from dios_sdk import WorkloadError
from dios_workforce import work_cli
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
    def inventory(self,*options):
        out=io.StringIO()
        with patch('sys.argv',['dios-workitem','--state-dir',self.config['state_dir'],'unregistered-uploads',*options]),redirect_stdout(out):
            self.assertEqual(work_cli.main(),0)
        return json.loads(out.getvalue())
    async def test_publication_check_is_read_only_and_requires_exact_receipt(self):
        await self.setup_upload()
        # IANA tzdb zone.tab (public domain).
        self.payload['content_base64']=base64.b64encode(b'JP\t+353916+1394441\tAsia/Tokyo').decode()
        publish=self.runtime.publish_file
        async def revoke(data,**options):
            result=await publish(data,**options)
            self.config['operators'][0]['role']='reader'
            return result
        self.runtime.publish_file=revoke
        await self.req('POST','/knowledge/uploads',self.payload,status=403)
        before=await asyncio.to_thread(self.inventory)
        item,=before['items']
        config=self.path/'config.json';config.write_text(json.dumps(self.config));config.chmod(0o600)
        async def status():
            view=await asyncio.to_thread(self.inventory,'--verify-config',str(config))
            return view['items'][0]['publication']['status']
        with patch.object(work_cli,'Client') as client:
            lookup=client.return_value.sdk.file_publication
            lookup.return_value=dict(ref=item['object_ref'],descriptor=dict(digest='sha256:'+item['sha256'],size=item['size']),
                                     blockers=['relation'],created_by='publisher:'+hashlib.sha256(b'JP').hexdigest(),lifecycle_revision=1)
            self.assertEqual(await status(),'matched')
            lookup.assert_called_once_with(idempotency_key=self.calls[0]['idempotency_key'])
            lookup.return_value['descriptor']['size']+=1
            self.assertEqual(await status(),'mismatch')
            lookup.side_effect=TimeoutError()
            self.assertEqual(await status(),'unconfirmed')
            client.return_value.sdk.delete_file_publication.assert_not_called()
        self.assertEqual(await asyncio.to_thread(self.inventory),before)
    async def test_permission_loss_after_publication_is_inventoried_until_replayed(self):
        for change in (dict(role='reader'),dict(department_ids=[self.other])):
            with self.subTest(change=change):
                await self.setup_upload();self.payload['idempotency_key']='lost-'+next(iter(change))
                original=self.runtime.publish_file;operator=self.config['operators'][0];saved=dict(operator)
                async def revoke(data,**kwargs):
                    result=await original(data,**kwargs);operator.update(change);return result
                self.runtime.publish_file=revoke
                await self.req('POST','/knowledge/uploads',self.payload,status=403)
                view=await asyncio.to_thread(self.inventory);self.assertEqual(view['unclassified_pending'],0)
                item,=view['items']
                self.assertEqual(item['object_ref'],dict(kind='file',id='uploaded',version=1))
                self.assertEqual((item['upload_id'],item['account'],item['actor'],item['space_id']),
                    (self.calls[0]['idempotency_key'],'runtime','admin',self.payload['space_id']))
                self.assertEqual(await asyncio.to_thread(self.inventory),view)
                operator.clear();operator.update(saved);self.runtime.publish_file=original
                await self.req('POST','/knowledge/uploads',self.payload)
                self.assertEqual(self.calls[0]['idempotency_key'],self.calls[1]['idempotency_key'])
                self.assertEqual(await asyncio.to_thread(self.inventory),dict(items=[],unclassified_pending=0))
    async def test_unconfirmed_or_remotely_denied_upload_is_not_reported_as_stored(self):
        await self.setup_upload()
        for error,status in ((TimeoutError(),503),(WorkloadError('ACCESS_DENIED'),502)):
            async def fail(data,**kwargs):raise error
            self.runtime.publish_file=fail
            await self.req('POST','/knowledge/uploads',self.payload,status=status)
            self.assertEqual(await asyncio.to_thread(self.inventory),dict(items=[],unclassified_pending=1))
