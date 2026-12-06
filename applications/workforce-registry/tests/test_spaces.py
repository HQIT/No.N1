import json
import hashlib
import unittest
import httpx
from dios_sdk import WorkloadError
import test_work_api as work_fixtures
from dios_workforce.registry import Registry
from dios_workforce.service import create_app

class SpaceTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=work_fixtures.WorkApiTests.asyncSetUp
    asyncTearDown=work_fixtures.WorkApiTests.asyncTearDown
    req=work_fixtures.WorkApiTests.req
    create_work=work_fixtures.WorkApiTests.create
    async def space(self):
        return await self.req('POST','/spaces',dict(name='协作空间',description='输入与成果',department_id=self.dep))
    async def link(self,s,**values):
        return await self.req('POST','/spaces/'+s['id']+'/links',dict(expected_version=s['version'],**values))
    async def object_setup(self):
        self.reads=0;self.denied=False
        async def version(kind,id,v):
            self.reads+=1
            if self.denied:raise WorkloadError('OBJECT_ACCESS_DENIED')
            return dict(descriptor=dict(size=3,digest='sha256:'+hashlib.sha256(b'abc').hexdigest()))
        async def download(kind,id,v):await version(kind,id,v);return b'abc'
        self.runtime.object_version=version;self.runtime.download_object=download
        return await self.link(await self.space(),kind='object',target_id='file-one',object_kind='file',object_version=1,employee_id='employee')

    async def test_crud_scope_readonly_archive_version(self):
        s=await self.space();url='/spaces/'+s['id']
        self.assertEqual((await self.req('GET','/spaces',who='scoped'))['items'],[])
        await self.req('GET',url,who='scoped',status=403)
        await self.req('POST','/spaces',dict(name='x',department_id=self.dep),who='reader',status=403)
        body=dict(name='renamed',description='',department_id=self.dep,expected_version=1,archived=True)
        s=await self.req('PUT',url,body);self.assertEqual(s['version'],2)
        await self.req('PUT',url,body,status=409)
        await self.req('POST',url+'/links',dict(expected_version=2,kind='employee',target_id='employee'),status=409)
        self.assertEqual(len((await self.req('GET','/spaces?archived=true',who='reader'))['items']),1)

    async def test_work_employee_links_restart_and_reverse_lookup(self):
        w=await self.create_work();s=await self.space()
        s=await self.link(s,kind='work',target_id=w['id']);s=await self.link(s,kind='employee',target_id='employee')
        await self.http.aclose();self.http=httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config,client_factory=lambda _:self.runtime)),base_url='http://test')
        detail=await self.req('GET','/spaces/'+s['id']);self.assertEqual(len(detail['links']),2)
        self.assertEqual((await self.req('GET','/spaces?work_id='+w['id']))['items'][0]['id'],s['id'])
        await self.req('GET','/spaces?work_id='+w['id'],who='scoped',status=403)

    async def test_object_reads_recheck_upstream_revocation(self):
        s=await self.object_setup();ref=s['links'][0];base=f"/spaces/{s['id']}/links/{ref['id']}"
        self.assertEqual((await self.req('GET',base+'/object'))['state'],'available')
        self.denied=True
        self.assertEqual((await self.req('GET',base+'/object'))['reason'],'OBJECT_ACCESS_DENIED')
        await self.req('GET',base+'/download',status=502)
        self.assertEqual(len((await self.req('GET','/spaces/'+s['id']))['links']),1)

    async def test_scoped_download_denied_before_sdk_and_unlink_revokes(self):
        s=await self.object_setup();ref=s['links'][0];base=f"/spaces/{s['id']}/links/{ref['id']}";before=self.reads
        await self.req('GET',base+'/download',who='scoped',status=403);self.assertEqual(before,self.reads)
        await self.req('POST',base+'/remove',dict(expected_version=s['version']))
        await self.req('GET',base+'/download',status=409);self.assertEqual(before,self.reads)

    async def test_employee_move_hides_reference_and_blocks_read(self):
        s=await self.object_setup();ref=s['links'][0]
        r=Registry(self.path/'state')
        with r.db:r.db.execute('UPDATE non1_assignments SET department_id=? WHERE employee=?',(self.other,'employee'))
        r.close()
        detail=await self.req('GET','/spaces/'+s['id']);self.assertFalse(detail['links'][0]['available']);self.assertNotIn('target_id',detail['links'][0])
        await self.req('GET',f"/spaces/{s['id']}/links/{ref['id']}/download",status=409)

    async def test_wrong_department_work_and_new_version_retains_old(self):
        w=await self.create_work();other=await self.req('POST','/spaces',dict(name='other',department_id=self.other))
        await self.req('POST','/spaces/'+other['id']+'/links',dict(expected_version=1,kind='work',target_id=w['id']),status=409)
        s=await self.object_setup();s=await self.link(s,kind='object',target_id='file-one',object_kind='file',object_version=2,employee_id='employee')
        self.assertEqual([x['object_version'] for x in s['links']],[1,2])

if __name__=='__main__':unittest.main()
