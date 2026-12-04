"""Single-enterprise installation, immutable root identity and setup access control."""
import asyncio
import tempfile
import unittest
from pathlib import Path
import httpx
from dios_workforce.service import create_app
from dios_workforce.registry import Registry
from dios_workforce.organization import Organization

class OrganizationSetupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)
        operators=[]
        for name,role,scope in [('admin','admin',None),('reader','reader',None),('scoped','admin',[])]:
            token=self.path/(name+'.token');token.write_text(name+'x'*40);token.chmod(0o600)
            operator=dict(id=name,role=role,token_file=str(token))
            if scope is not None:operator['department_ids']=scope
            operators.append(operator)
        self.config=dict(state_dir=str(self.path/'state'),operators=operators,accounts={},templates={})
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config)),base_url='http://test')
    async def asyncTearDown(self):
        await self.client.aclose();self.tmp.cleanup()
    async def request(self,method,path,body=None,actor='admin',status=200):
        headers={'Authorization':'Bearer '+(self.path/(actor+'.token')).read_text()} if actor else {}
        response=await self.client.request(method,'/api/v1'+path,json=body,headers=headers)
        self.assertEqual(response.status_code,status,response.text)
        return response.json()
    async def test_empty_install_requires_admin_setup_before_use(self):
        s=await self.request('GET','/state')
        self.assertIsNone(s['organization_root']);self.assertEqual(s['organization'],'')
        for key in ('departments','members','employees','work'):self.assertEqual(s[key],[])
        denied=await self.request('POST','/departments',{'name':'Premature'},status=409)
        self.assertEqual(denied['error'],'ORGANIZATION_SETUP_REQUIRED')
        for actor,status in [(None,401),('reader',403),('scoped',403)]:
            await self.request('PUT','/organization',dict(name='Owner',expected_version=0),actor=actor,status=status)
        await self.request('PUT','/organization',dict(name='  ',expected_version=0),status=422)
        root=await self.request('PUT','/organization',dict(name='Enterprise',expected_version=0))
        self.assertEqual(root['version'],1)
        dept=await self.request('POST','/departments',dict(name='Sales'))
        self.assertIsNone(dept['parent_id'])
        self.assertEqual((await self.request('GET','/state'))['organization_root']['id'],root['id'])
    async def test_singleton_repeated_setup_conflict_rename_restart_keeps_identity(self):
        bodies=[dict(name=n,expected_version=0) for n in ('First','Second')]
        auth={'Authorization':'Bearer '+(self.path/'admin.token').read_text()}
        results=await asyncio.gather(*(self.client.put('/api/v1/organization',json=b,headers=auth) for b in bodies))
        self.assertEqual(sorted(x.status_code for x in results),[200,409])
        root=(await self.request('GET','/state'))['organization_root']
        dept=await self.request('POST','/departments',dict(name='Sales'))
        renamed=await self.request('PUT','/organization',dict(name='Renamed',expected_version=1))
        self.assertEqual(renamed['id'],root['id']);self.assertEqual(renamed['version'],2)
        await self.request('PUT','/organization',dict(name='Stale',expected_version=1),status=409)
        await self.client.aclose()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config)),base_url='http://test')
        state=await self.request('GET','/state')
        self.assertEqual(state['organization_root'],renamed);self.assertEqual(state['departments'][0]['id'],dept['id'])
        await self.request('DELETE','/organization',{},status=405)
    async def test_legacy_config_imports_once_preserves_data_and_audit(self):
        r=Registry(self.config['state_dir'])
        org=Organization(r);d=org.save_department(dict(name='Existing',active=True,parent_id=None,leader_id=None,expected_version=0),'old-admin');r.close()
        self.config['organization']='Configured owner'
        s=await self.request('GET','/state');root=s['organization_root']
        self.assertEqual(s['organization'],'Configured owner');self.assertEqual(s['departments'][0]['id'],d['id'])
        changed=await self.request('PUT','/organization',dict(name='New name',expected_version=1))
        self.config['organization']='Obsolete config'
        s=await self.request('GET','/state')
        self.assertEqual(s['organization_root'],changed);self.assertEqual(changed['id'],root['id'])
        r=Registry(self.config['state_dir'])
        try:
            events=[x[0] for x in r.db.execute("SELECT action FROM non1_audit WHERE resource=?",(root['id'],))]
            self.assertEqual(events,['organization.initialized','organization.updated'])
            self.assertEqual(r.db.execute('SELECT count(*) FROM non1_organization').fetchone()[0],1)
        finally:r.close()
