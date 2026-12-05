"""Changed-point qualification: SCIM HTTP source -> review -> atomic organization import."""
import copy
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from dios_directory.directory import PROVIDER
from dios_directory.mapping import USER, GROUP, LIST
from dios_workforce.directory import local_id
from dios_workforce.organization import Organization
from dios_workforce.registry import Registry, RegistryError
from dios_workforce.service import create_app
import test_organization_setup as setup


class DirectoryTests(unittest.IsolatedAsyncioTestCase):
    request=setup.OrganizationSetupTests.request

    async def asyncSetUp(self):
        await setup.OrganizationSetupTests.asyncSetUp(self)
        self.users=[dict(schemas=[USER],id='u1',externalId='employee-001',userName='zhang',displayName='张三',active=True,
                         meta={'version':'W/"1"','lastModified':'2026-12-05T01:00:00Z'}),
                    dict(schemas=[USER],id='u2',userName='li',displayName='李四',active=True)]
        self.groups=[dict(schemas=[GROUP],id='sales',displayName='销售部',members=[{'value':'u1'},{'value':'u2'}]),
                     dict(schemas=[GROUP],id='engineering',displayName='技术组',members=[{'value':'u1'}])]
        self.fault=None;self.calls=0;owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                owner.calls+=1
                if self.headers.get('Authorization')!='Bearer source-test':
                    self.send_response(401);self.end_headers();return
                path=urlsplit(self.path)
                if owner.fault in ('unavailable','limited'):
                    self.send_response(429 if owner.fault=='limited' else 503)
                    self.send_header('Retry-After','3');self.end_headers();return
                if path.path.endswith('ServiceProviderConfig'):
                    value=dict(schemas=[PROVIDER],**{k:{'supported':False} for k in ('patch','bulk','filter','changePassword','sort','etag')})
                else:
                    rows=copy.deepcopy(owner.users if path.path.endswith('Users') else owner.groups)
                    if owner.fault=='drift' and path.path.endswith('Users'):rows[0]['displayName']='Changed '+str(owner.calls)
                    start=int(parse_qs(path.query)['startIndex'][0]);page=rows[start-1:start]
                    if owner.fault=='empty' and start==2:page=[]
                    if owner.fault=='duplicate' and start==2:page=rows[:1]
                    value=dict(schemas=[LIST],Resources=page,totalResults=len(rows),startIndex=start,itemsPerPage=len(page))
                raw=json.dumps(value,ensure_ascii=False).encode()
                self.send_response(200);self.send_header('Content-Type','application/scim+json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        token=self.path/'scim.token';token.write_text('source-test');token.chmod(0o600)
        self.config['directory_sources']={'company':dict(name='Enterprise directory',base_url=f'http://127.0.0.1:{self.server.server_port}/scim/v2',token_file=str(token),
              department_groups=[dict(group_id='sales'),dict(group_id='engineering',parent_group_id='sales')])}
        await self.restart()
        await self.request('PUT','/organization',dict(name='Enterprise',expected_version=0))

    async def restart(self):
        await self.client.aclose()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.config)),base_url='http://test')

    async def asyncTearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join()
        await setup.OrganizationSetupTests.asyncTearDown(self)

    async def preview(self,status=200):return await self.request('POST','/directory/company/preview',{},status=status)
    async def apply(self,plan,status=200):return await self.request('POST','/directory/plans/'+plan['id']+'/apply',{},status=status)

    async def test_paginated_preview_confirm_history_and_idempotent_restart(self):
        plan=await self.preview()
        self.assertEqual(plan['conflicts'],[])
        self.assertEqual(plan['counts'],{'users':2,'groups':2})
        self.assertEqual((await self.request('GET','/state'))['members'],[])
        self.assertEqual((await self.apply(plan))['status'],'applied')
        state=await self.request('GET','/state')
        self.assertEqual(len(state['departments']),2);self.assertEqual(len(state['members']),2)
        member=next(x for x in state['members'] if x['name']=='张三')
        self.assertEqual(len(member['memberships']),2);self.assertFalse(member['can_edit'])
        self.assertEqual(member['directory_source'],'company')
        self.assertEqual(state['employees'],[]);self.assertEqual(state['accounts'],[])
        await self.restart();calls=self.calls;await self.apply(plan)
        self.assertEqual(self.calls,calls)
        self.assertEqual((await self.request('GET','/state'))['members'],state['members'])
        history=await self.request('GET','/directory/sources')
        self.assertEqual(history[0]['history'][0]['status'],'applied')
        self.assertNotIn('token_file',json.dumps(history));self.assertNotIn('base_url',json.dumps(history))
        nochange=await self.preview();self.assertEqual(nochange['changes'],[])
        await self.apply(nochange)
        self.assertEqual((await self.request('GET','/state'))['members'],state['members'])

    async def test_source_owned_fields_block_local_edits_and_deletion(self):
        await self.apply(await self.preview())
        state=await self.request('GET','/state');member=state['members'][0];department=state['departments'][0]
        for method,path,body in [('PUT','/members/'+member['id'],dict(name='Local override',department_id=member['department_id'],expected_version=1)),
                                 ('DELETE','/members/'+member['id'],dict(expected_version=1)),
                                 ('PUT','/departments/'+department['id'],dict(name='Local override',expected_version=1)),
                                 ('DELETE','/departments/'+department['id'],dict(expected_version=1))]:
            error=await self.request(method,path,body,status=409);self.assertEqual(error['error'],'DIRECTORY_MANAGED_FIELD')

    async def test_stop_restore_bound_operator_and_preserve_member_identity(self):
        await self.apply(await self.preview())
        self.config['operators'][1]['directory_binding']={'source':'company','resource_id':'u1'}
        await self.request('GET','/state',actor='reader')
        self.users[0]['active']=False;self.users[0]['meta']['lastModified']='2026-12-05T02:00:00Z'
        plan=await self.preview();self.assertIn('disable',[x['action'] for x in plan['changes']]);await self.apply(plan)
        await self.request('GET','/state',actor='reader',status=401)
        self.users[0]['active']=True;self.users[0]['meta']['lastModified']='2026-12-05T03:00:00Z'
        await self.apply(await self.preview());await self.request('GET','/state',actor='reader')
        state=await self.request('GET','/state');self.assertEqual(len(state['members']),2)
        self.assertEqual(next(m for m in state['members'] if m['name']=='张三')['id'],local_id('company','users','u1'))

    async def test_partial_duplicate_unknown_members_and_nested_groups_rejected(self):
        for fault in ('empty','duplicate'):
            self.fault=fault;await self.preview(status=409)
        self.fault=None
        self.groups[0]['members'].append({'value':'absent'});await self.preview(status=409)
        self.groups[0]['members']=[{'value':'engineering','type':'Group'}];await self.preview(status=409)
        self.assertEqual((await self.request('GET','/state'))['members'],[])
        self.assertEqual((await self.request('GET','/directory/sources'))[0]['history'],[])

    async def test_missing_record_and_older_version_do_not_remove_or_overwrite(self):
        await self.apply(await self.preview());state=await self.request('GET','/state')
        self.users[0]['meta']['lastModified']='2026-12-04T01:00:00Z'
        plan=await self.preview();self.assertIn('DIRECTORY_OLDER_SOURCE_VERSION',[c['code'] for c in plan['conflicts']]);await self.apply(plan,status=409)
        self.users=self.users[:1];self.groups[0]['members']=[{'value':'u1'}]
        plan=await self.preview();self.assertIn('DIRECTORY_MISSING_RECORD',[c['code'] for c in plan['conflicts']]);await self.apply(plan,status=409)
        self.assertEqual((await self.request('GET','/state'))['members'],state['members'])

    async def test_preview_rechecks_source_configuration_local_state_expiry_and_latest(self):
        plan=await self.preview();self.users[0]['displayName']='张三改名'
        self.assertEqual((await self.apply(plan,status=409))['error'],'DIRECTORY_SOURCE_CHANGED')
        plan=await self.preview();await self.request('POST','/departments',{'name':'Local'})
        self.assertEqual((await self.apply(plan,status=409))['error'],'DIRECTORY_LOCAL_CHANGED')
        plan=await self.preview();self.config['directory_sources']['company']['name']='Renamed source'
        self.assertEqual((await self.apply(plan,status=409))['error'],'DIRECTORY_CONFIGURATION_CHANGED')
        plan=await self.preview()
        with patch('dios_workforce.directory.time.time',return_value=plan['expires_at']+1):
            self.assertEqual((await self.apply(plan,status=409))['error'],'DIRECTORY_PLAN_EXPIRED')
        old=await self.preview();await self.preview()
        self.assertEqual((await self.apply(old,status=409))['error'],'DIRECTORY_PLAN_SUPERSEDED')

    async def test_network_limit_retry_and_endpoint_identity(self):
        plan=await self.preview()
        for fault in ('unavailable','limited'):
            self.fault=fault;error=await self.apply(plan,status=503)
            if fault=='limited':self.assertEqual(error['retry_after'],3)
            self.assertEqual((await self.request('GET','/state'))['members'],[])
        self.fault=None;await self.apply(plan)
        self.config['directory_sources']['company']['base_url']+='/'  # normalized endpoint identity
        await self.preview()
        with patch('dios_directory.directory.DirectoryClient.snapshot',return_value={'users':{},'groups':{},'capabilities':{}}):
            self.config['directory_sources']['company']['base_url']='https://changed.invalid'
            self.assertEqual((await self.preview(status=409))['error'],'DIRECTORY_SOURCE_ENDPOINT_CHANGED')

    async def test_scope_and_conflicting_department_mapping(self):
        for actor in ('reader','scoped'):
            await self.request('GET','/directory/sources',actor=actor,status=403)
            await self.request('POST','/directory/company/preview',{},actor=actor,status=403)
        await self.request('POST','/departments',dict(name='销售部'))
        plan=await self.preview()
        self.assertIn('DIRECTORY_LOCAL_DEPARTMENT_CONFLICT',[c['code'] for c in plan['conflicts']])
        await self.apply(plan,status=409)
        self.assertEqual((await self.request('GET','/state'))['members'],[])

    async def test_atomic_failure_and_same_plan_retry(self):
        plan=await self.preview();original=Organization.save_member
        def fail_second(o,value,actor,*args,**kwargs):
            if value['name']=='李四':raise RegistryError('TEST_WRITE_FAILURE')
            return original(o,value,actor,*args,**kwargs)
        with patch.object(Organization,'save_member',fail_second):await self.apply(plan,status=409)
        state=await self.request('GET','/state');self.assertEqual(state['members'],[]);self.assertEqual(state['departments'],[])
        self.assertEqual((await self.request('GET','/directory/plans/'+plan['id']))['status'],'preview')
        await self.apply(plan)
        self.assertEqual(len((await self.request('GET','/state'))['members']),2)

    async def test_movement_and_department_parent_mapping_keep_local_ids(self):
        await self.apply(await self.preview())
        self.groups[0]['members']=[{'value':'u2'}]
        plan=await self.preview();self.assertEqual(plan['conflicts'],[]);await self.apply(plan)
        state=await self.request('GET','/state')
        member=next(m for m in state['members'] if m['name']=='张三')
        self.assertEqual(member['department_id'],local_id('company','groups','engineering'))
        self.assertEqual(len(member['memberships']),1)
        group=next(d for d in state['departments'] if d['name']=='技术组')
        self.assertEqual(group['parent_id'],local_id('company','groups','sales'))
        self.config['directory_sources']['company']['department_groups'][1]['parent_group_id']=None
        plan=await self.preview();self.assertEqual(plan['conflicts'],[]);await self.apply(plan)
        self.assertIsNone(next(d for d in (await self.request('GET','/state'))['departments'] if d['id']==group['id'])['parent_id'])

    async def test_source_drift_invalid_shapes_and_explicit_empty_group(self):
        self.fault='drift';await self.preview(status=409);self.fault=None
        self.users[0]['schemas']=USER;await self.preview(status=409);self.users[0]['schemas']=[USER]
        self.users[0]['active']='false';await self.preview(status=409);self.users[0]['active']=True
        self.groups[1].pop('members')
        plan=await self.preview();self.assertEqual(plan['conflicts'],[]);await self.apply(plan)
        member=next(m for m in (await self.request('GET','/state'))['members'] if m['name']=='张三')
        self.assertEqual(len(member['memberships']),1)

    async def test_invalid_mapping_and_preview_access_are_rejected(self):
        plan=await self.preview()
        for actor in ('reader','scoped'):
            await self.request('GET','/directory/plans/'+plan['id'],actor=actor,status=403)
            await self.request('POST','/directory/plans/'+plan['id']+'/apply',{},actor=actor,status=403)
        self.config['directory_sources']['company']['department_groups'][0]['parent_group_id']='engineering'
        self.assertEqual((await self.preview(status=409))['error'],'DIRECTORY_DEPARTMENT_CYCLE')

    async def test_local_job_assignment_survives_source_update_and_preview(self):
        await self.apply(await self.preview())
        state=await self.request('GET','/state');m=next(x for x in state['members'] if x['name']=='张三')
        j=await self.request('POST','/jobs',dict(name='技术顾问',responsibilities='技术支持'))
        dep=m['department_id']
        await self.request('PUT','/members/'+m['id']+'/jobs',dict(expected_version=m['version'],assignments=[dict(department_id=dep,job_id=j['id'])]))
        self.users[0]['displayName']='张三更新';self.users[0]['meta']['version']='W/"2"';self.users[0]['meta']['lastModified']='2026-12-05T02:00:00Z'
        await self.apply(await self.preview())
        updated=next(x for x in (await self.request('GET','/state'))['members'] if x['id']==m['id'])
        self.assertEqual(updated['name'],'张三更新');self.assertEqual(next(x for x in updated['memberships'] if x['department_id']==dep)['job_id'],j['id'])
        self.assertFalse(updated['can_edit']);self.assertTrue(updated['can_assign_jobs'])
