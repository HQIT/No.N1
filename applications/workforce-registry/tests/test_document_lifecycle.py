import base64,hashlib,unittest
from fastapi.responses import Response
import test_work_api as fixtures

class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.WorkApiTests.asyncSetUp
    asyncTearDown=fixtures.WorkApiTests.asyncTearDown
    req=fixtures.WorkApiTests.req
    async def setup_document(self):
        self.receipts={};self.files={};self.calls=[]
        async def publish(data,**options):
            key=options['idempotency_key'];self.calls.append(options)
            if key in self.receipts:return self.receipts[key]
            ref=dict(kind='file',id=options.get('object_id','file-'+str(len(self.receipts)+1)),version=options.get('expected_version',0)+1)
            self.files[ref['version']]=data
            result=dict(ref=ref,descriptor=dict(digest='sha256:'+hashlib.sha256(data).hexdigest(),size=len(data)))
            self.receipts[key]=result;return result
        async def obj(kind,id,version):return dict(ref=dict(kind=kind,id=id,version=version),descriptor={})
        async def download(kind,id,version):return self.files[version]
        self.runtime.publish_file=publish;self.runtime.object_version=obj;self.runtime.download_object=download
        self.space=await self.req('POST','/spaces',dict(name='documents',department_id=self.dep))
        self.payload=dict(name='v1.txt',space_id=self.space['id'],employee_id='employee',expected_version=1,idempotency_key='first',content_base64=base64.b64encode(b'v1').decode(),media_type='text/plain')
        self.doc=await self.req('POST','/knowledge/uploads',self.payload)
    async def action(self,row,action,**kwargs):
        return await self.req('POST','/knowledge/'+row['id']+'/lifecycle',dict(expected_version=row['version'],action=action),**kwargs)
    async def test_new_version_replay_and_old_version_read(self):
        await self.setup_document()
        value=dict(self.payload,document_id=self.doc['id'],document_version=1,idempotency_key='second',name='v2.txt',content_base64=base64.b64encode(b'v2').decode())
        newer=await self.req('POST','/knowledge/uploads',value)
        self.assertEqual(newer['id'],self.doc['id']);self.assertEqual(newer['version'],2)
        again=await self.req('POST','/knowledge/uploads',value);self.assertEqual(newer,again)
        history=(await self.req('GET','/knowledge/'+self.doc['id']+'/versions'))['items']
        self.assertEqual([v['object_version'] for v in history],[2,1]);self.assertEqual(self.files,{1:b'v1',2:b'v2'})
        for version in history:
            path='/api/v1/spaces/'+self.space['id']+'/links/'+version['link_id']+'/download'
            result=await self.http.get(path,headers={'Authorization':'Bearer '+(self.path/'reader.token').read_text()})
            self.assertEqual(result.content,self.files[version['object_version']])
        await self.req('POST','/spaces/'+self.space['id']+'/links/'+self.doc['link_id']+'/remove',dict(expected_version=3),status=409)
    async def test_archive_delete_restore_gate_all_local_read_paths(self):
        await self.setup_document()
        archived=await self.action(self.doc,'archive');self.assertEqual(archived['lifecycle'],'archived')
        await self.req('GET','/spaces/'+self.space['id']+'/links/'+self.doc['link_id']+'/object',status=409)
        self.assertEqual((await self.req('GET','/knowledge',who='reader'))['items'],[])
        deleted=await self.action(archived,'delete');self.assertEqual(deleted['lifecycle'],'deleted')
        restored=await self.action(deleted,'restore');self.assertEqual(restored['lifecycle'],'archived')
        active=await self.action(restored,'restore');self.assertEqual(active['lifecycle'],'active')
        result=await self.req('GET','/spaces/'+self.space['id']+'/links/'+self.doc['link_id']+'/object')
        self.assertEqual(result['state'],'available');self.assertEqual(self.files[1],b'v1')
        await self.action(self.doc,'archive',status=409)
    async def test_lifecycle_permissions_and_archived_version_upload(self):
        await self.setup_document()
        await self.action(self.doc,'delete',who='reader',status=403)
        await self.action(self.doc,'delete',who='scoped',status=403)
        archived=await self.action(self.doc,'archive')
        await self.req('POST','/knowledge/uploads',dict(self.payload,document_id=self.doc['id'],document_version=archived['version'],idempotency_key='v2'),status=409)
        self.assertEqual(len(self.calls),1)
    async def test_pending_retry_after_unrelated_space_change(self):
        await self.setup_document();original=self.runtime.publish_file;first=True
        async def fail_once(data,**kw):
            nonlocal first
            out=await original(data,**kw)
            if first:first=False;raise TimeoutError()
            return out
        self.runtime.publish_file=fail_once
        payload=dict(self.payload,expected_version=2,idempotency_key='pending')
        await self.req('POST','/knowledge/uploads',payload,status=503)
        await self.req('PUT','/spaces/'+self.space['id'],dict(name='renamed space',description='',department_id=self.dep,expected_version=2,archived=False))
        saved=await self.req('POST','/knowledge/uploads',payload)
        self.assertEqual(saved['name'],'v1.txt')
        self.assertEqual(self.calls[-1]['idempotency_key'],self.calls[-2]['idempotency_key'])

    async def test_owned_alias_cannot_bypass_archive(self):
        await self.setup_document()
        await self.req('POST','/spaces/'+self.space['id']+'/links',dict(expected_version=2,kind='object',target_id='file-1',title='alias',employee_id='employee',object_kind='file',object_version=1))
        await self.action(self.doc,'archive')
        detail=await self.req('GET','/spaces/'+self.space['id'])
        self.assertTrue(all(not link['available'] for link in detail['links']))
    async def test_external_binding_archive_leaves_source_and_independent_link_intact(self):
        await self.setup_document()
        space=await self.req('POST','/spaces/'+self.space['id']+'/links',dict(expected_version=2,kind='object',target_id='external',title='external reference',employee_id='employee',object_kind='file',object_version=1))
        link=space['links'][-1]
        source=await self.req('POST','/knowledge',dict(name='external',space_id=self.space['id'],link_id=link['id'],source_id='external-source'))
        archived=await self.action(source,'archive')
        await self.req('POST','/knowledge/'+source['id']+'/search',dict(query='any'),status=409)
        observed=await self.req('GET','/spaces/'+self.space['id']+'/links/'+link['id']+'/object')
        self.assertEqual(observed['state'],'available')
        self.assertFalse(archived['owned']);self.assertEqual(len(self.calls),1)
