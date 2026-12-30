import asyncio
import base64
from contextlib import closing,redirect_stdout
import hashlib
import io
import json
import unittest
from unittest.mock import patch
from dios_sdk import WorkloadError
from dios_workforce import document_lifecycle,knowledge_citations,knowledge_index,work_cli
from dios_workforce.registry import Registry,encoded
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
    async def test_publication_link_requires_manager_and_matching_digest(self):
        await self.setup_upload()
        data={k:self.payload[k] for k in ('employee_id','space_id','expected_version','idempotency_key')}
        data.update(id='doc',revision=1,generation='current')
        text=base64.b64decode(self.payload['content_base64']).decode()
        with patch('dios_workforce.published_library.request') as fetch:
            await self.req('POST','/knowledge/library/link',data,who='reader',status=403)
            fetch.assert_not_awaited()
            fetch.return_value=dict(text=text,name=self.payload['name'],digest='')
            await self.req('POST','/knowledge/library/link',data,status=409)
            self.assertFalse(self.calls)
            fetch.return_value['digest']=hashlib.sha256(text.encode()).hexdigest()
            stored=await self.req('POST','/knowledge/library/link',data)
            self.assertEqual(stored['source_id'],'library:'+data['id'])
            await self.req('POST','/knowledge/'+stored['id']+'/index',dict(expected_version=1),status=409)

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
    def inventory(self,*options,action='unregistered-uploads',code=0):
        out=io.StringIO()
        with patch('sys.argv',['dios-workitem','--state-dir',self.config['state_dir'],action,*options]),redirect_stdout(out):
            self.assertEqual(work_cli.main(),code,out.getvalue())
        return json.loads(out.getvalue())
    async def pending_receipt(self):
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
        self.config['operators'][0]['role']='admin';self.runtime.publish_file=publish
        self.client=self.enterContext(patch.object(work_cli,'Client')).return_value
        self.client.identity=self.runtime.identity
        self.lookup=self.client.sdk.file_publication
        self.lookup.return_value=dict(ref=item['object_ref'],descriptor=dict(digest='sha256:'+item['sha256'],size=item['size']),
                                     blockers=[],created_by='publisher:'+hashlib.sha256(b'JP').hexdigest(),lifecycle_revision=0)
        self.options=['--verify-config',str(config)]
        self.upload_id=item['upload_id']
        return before
    async def change(self,*args,error=False):
        return await asyncio.to_thread(self.inventory,*self.options,'--id',self.upload_id,*args,
                                      action='resume-upload' if args else 'pause-upload',code=2 if error else 0)
    async def test_publication_check_is_read_only_and_requires_exact_receipt(self):
        before=await self.pending_receipt()
        async def status():
            view=await asyncio.to_thread(self.inventory,*self.options)
            return view['items'][0]['publication']['status']
        self.lookup.return_value['blockers']=['relation']
        self.assertEqual(await status(),'matched')
        self.lookup.assert_called_once_with(idempotency_key=self.calls[0]['idempotency_key'])
        self.assertEqual(await self.change(error=True),dict(error='PUBLICATION_BLOCKED'))
        self.lookup.return_value['descriptor']['size']+=1
        self.assertEqual(await status(),'mismatch')
        self.assertEqual(await self.change(error=True),dict(error='PUBLICATION_NOT_VERIFIED'))
        self.lookup.side_effect=TimeoutError()
        self.assertEqual(await status(),'unconfirmed')
        self.client.sdk.delete_file_publication.assert_not_called()
        self.assertEqual(await asyncio.to_thread(self.inventory),before)
    async def test_pause_blocks_inflight_replay_and_alias_until_verified_resume(self):
        await self.pending_receipt()
        publish=self.runtime.publish_file
        async def pause(data,**options):
            result=await publish(data,**options)
            self.hold=(await self.change())['registration_hold']
            return result
        self.runtime.publish_file=pause
        for _ in range(2):
            response=await self.req('POST','/knowledge/uploads',self.payload,status=409)
            self.assertEqual(response['error'],'UPLOAD_REGISTRATION_PAUSED')
        self.assertEqual(len(self.calls),2)
        other=await self.req('POST','/spaces',dict(name='other',department_id=self.dep))
        link=dict(kind='object',object_kind='file',target_id='uploaded',object_version=1,employee_id='employee',expected_version=1)
        await self.req('POST','/spaces/'+other['id']+'/links',link,status=409)
        async def version(*args):return {}
        self.runtime.object_version=version
        await self.req('POST','/spaces/'+other['id']+'/links',dict(link,object_version=2))
        self.assertEqual(await self.change('--hold-id','stale',error=True),dict(error='UPLOAD_HOLD_CHANGED'))
        self.lookup.side_effect=WorkloadError('ACCESS_DENIED')
        self.assertEqual(await self.change('--hold-id',self.hold,error=True),dict(error='PUBLICATION_NOT_VERIFIED'))
        self.assertEqual((await asyncio.to_thread(self.inventory))['items'][0]['registration_hold'],self.hold)
        self.lookup.side_effect=None
        self.assertIsNone((await self.change('--hold-id',self.hold))['registration_hold'])
        self.runtime.publish_file=publish
        await self.req('POST','/knowledge/uploads',self.payload)
        self.assertEqual((await asyncio.to_thread(self.inventory))['items'],[])
        self.client.sdk.delete_file_publication.assert_not_called()
    async def test_pause_rechecks_after_remote_lookup_and_rejects_replaced_account(self):
        await self.pending_receipt()
        original=self.runtime.owner['id'];self.runtime.owner['id']='replacement'
        self.assertEqual(await self.change(error=True),dict(error='EMPLOYEE_IDENTITY_MISMATCH'))
        self.runtime.owner['id']=original
        async def register():
            await self.req('POST','/knowledge/uploads',self.payload)
            return await self.runtime.identity()
        self.client.identity=register
        self.assertEqual(await self.change(error=True),dict(error='UPLOAD_CHANGED'))
    async def test_pause_protects_detached_historical_reference(self):
        await self.pending_receipt()
        async def version(*args):return {}
        self.runtime.object_version=version
        space=self.payload['space_id'];path='/spaces/'+space+'/links'
        link=dict(kind='object',object_kind='file',target_id='uploaded',object_version=1,employee_id='employee',expected_version=1)
        saved=await self.req('POST',path,link)
        self.assertEqual(await self.change(error=True),dict(error='UPLOAD_REFERENCED'))
        lid=saved['links'][0]['id']
        await self.req('POST','/knowledge',dict(name='external',space_id=space,link_id=lid,source_id='source'))
        await self.req('POST',path+'/'+lid+'/remove',dict(expected_version=2))
        self.assertEqual((await asyncio.to_thread(self.inventory))['items'][0]['local_references'],0)
        self.assertEqual(await self.change(error=True),dict(error='UPLOAD_REFERENCED'))
    async def test_local_blockers_match_exact_object_version(self):
        await self.pending_receipt()
        ref=self.lookup.return_value['ref'];target=dict(object_ref=ref)
        with closing(Registry(self.config['state_dir'])) as r:
            knowledge_citations.table(r);knowledge_index.latest(r,'link')
            for sql,payload in (
                ("INSERT INTO non1_work_citations VALUES ('w',1,'call','src','binding',?,0)",target),
                ("INSERT INTO non1_index_jobs VALUES ('link','runtime',1,'key',?,NULL)",target),
                ("INSERT INTO submissions VALUES ('employee','key',?,'digest',1,'pending',NULL)",
                 dict(input_payload=dict(knowledge_sources=[target]))),
                ("INSERT INTO non1_unregistered_uploads VALUES ('other',?,0)",target)):
                r.db.execute(sql,(encoded(payload),))
                self.assertTrue(document_lifecycle._referenced(r.db,self.upload_id,ref))
                self.assertFalse(document_lifecycle._referenced(r.db,self.upload_id,dict(ref,version=2)))
                r.db.rollback()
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
