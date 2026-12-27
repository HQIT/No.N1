"""No.N+1 membership and RBAC mappings; no IdP credentials or runtime grants."""
import json
from uuid import uuid4, uuid5, NAMESPACE_URL
from .registry import check, encoded

ROLES=[dict(id='organization_admin',name='组织管理员',operations=['read','manage'],scope='organization'),
       dict(id='department_admin',name='部门管理员',operations=['read','manage'],scope='departments'),
       dict(id='reader',name='只读成员',operations=['read'],scope='departments')]

def scim_group_id(source, resource):
    return 'scim-'+uuid5(NAMESPACE_URL,encoded([source,resource])).hex


def directory_member(db, binding):
    row = db.execute("SELECT m.id FROM non1_directory_ownership d JOIN non1_members m ON m.id=d.local_id "
                     "WHERE d.source=? AND d.kind='users' AND d.resource_id=? AND m.active=1 AND m.deleted_at IS NULL",
                     (binding['source'], binding['resource_id'])).fetchone()
    return row[0] if row else None


class Authorization:
    def __init__(self,o):
        self.o,self.db=o,o.db
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS non1_access_groups(id TEXT PRIMARY KEY,name TEXT NOT NULL,members TEXT NOT NULL,active INTEGER NOT NULL,version INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS non1_access_bindings(operator TEXT PRIMARY KEY,member_id TEXT,version INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS non1_access_grants(group_id TEXT PRIMARY KEY,grants TEXT NOT NULL,version INTEGER NOT NULL);
        """)

    def groups(self):
        rows=[dict(id=x['id'],name=x['name'],member_ids=json.loads(x['members']),active=bool(x['active']),version=x['version'],source=None)
              for x in self.db.execute('SELECT * FROM non1_access_groups ORDER BY rowid')]
        exists=self.db.execute("SELECT 1 FROM sqlite_master WHERE name='non1_directory_resources'").fetchone()
        if exists:
            for x in self.db.execute("SELECT * FROM non1_directory_resources WHERE kind='groups' ORDER BY source,resource_id"):
                value=json.loads(x['payload']);members=[]
                for uid in value.get('members',[]):
                    m=self.db.execute("SELECT local_id FROM non1_directory_ownership WHERE source=? AND kind='users' AND resource_id=?",(x['source'],uid)).fetchone()
                    if m:members.append(m[0])
                rows.append(dict(id=scim_group_id(x['source'],x['resource_id']),name=value['name'],member_ids=members,active=True,version=0,source=x['source']))
        grants={x['group_id']:dict(grants=json.loads(x['grants']),grant_version=x['version']) for x in self.db.execute('SELECT * FROM non1_access_grants')}
        return [dict(x,**grants.get(x['id'],dict(grants=[],grant_version=0))) for x in rows]

    def save_group(self,value,actor,id=None):
        old=self.db.execute('SELECT * FROM non1_access_groups WHERE id=?',(id,)).fetchone() if id else None
        check(id is None or old is not None,'LOCAL_GROUP_REQUIRED')
        check(value['expected_version']==(old['version'] if old else 0),'ACCESS_VERSION_CONFLICT')
        check(len(set(value['member_ids']))==len(value['member_ids']),'DUPLICATE_GROUP_MEMBER')
        for member in value['member_ids']:self.o.active('members',member)
        id=id or 'group-'+uuid4().hex
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO non1_access_groups VALUES (?,?,?,?,?)',(id,value['name'],encoded(value['member_ids']),value['active'],(old['version']+1 if old else 1)))
            self.o.audit(actor,'access.group.saved',id,value)
        return next(g for g in self.groups() if g['id']==id)

    def grant(self,id,value,actor):
        group=next((g for g in self.groups() if g['id']==id),None);check(group is not None,'GROUP_NOT_FOUND')
        check(value['expected_version']==group['grant_version'],'ACCESS_VERSION_CONFLICT')
        for grant in value['grants']:
            role=next((r for r in ROLES if r['id']==grant['role']),None);check(role is not None,'UNKNOWN_ACCESS_ROLE')
            ids=grant['department_ids'];check(len(ids)==len(set(ids)),'INVALID_OPERATOR_SCOPE')
            check((not ids) if role['scope']=='organization' else bool(ids),'ROLE_SCOPE_REQUIRED')
            for id_ in ids:self.o.active('departments',id_)
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO non1_access_grants VALUES (?,?,?)',(id,encoded(value['grants']),group['grant_version']+1))
            self.o.audit(actor,'access.grants.saved',id,value)
        return next(g for g in self.groups() if g['id']==id)

    def bind(self,id,value,actor,config):
        check(id!=actor,'SELF_ACCESS_BINDING_PROTECTED')
        check(any(x['id']==id for x in config['operators']),'OPERATOR_NOT_FOUND')
        old=self.db.execute('SELECT * FROM non1_access_bindings WHERE operator=?',(id,)).fetchone()
        check(value['expected_version']==(old['version'] if old else 0),'ACCESS_VERSION_CONFLICT')
        if value['member_id']:self.o.active('members',value['member_id'])
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO non1_access_bindings VALUES (?,?,?)',(id,value['member_id'],old['version']+1 if old else 1))
            self.o.audit(actor,'access.identity.bound',id,value)
        return dict(self.db.execute('SELECT * FROM non1_access_bindings WHERE operator=?',(id,)).fetchone())

    def member_scope(self,operator):
        binding=self.db.execute('SELECT * FROM non1_access_bindings WHERE operator=?',(operator['id'],)).fetchone()
        if not binding:return None
        member=self.db.execute('SELECT * FROM non1_members WHERE id=?',(binding['member_id'],)).fetchone()
        if member is None or not member['active'] or member['deleted_at']:return None,set()
        affiliations={m['department_id'] for m in self.o.memberships(member['id']) if self.o.get('departments',m['department_id'])['active'] and not self.o.get('departments',m['department_id'])['deleted_at']}
        return member['id'],affiliations

    def resolve(self,operator):
        scope=self.member_scope(operator)
        if scope is None:return operator
        member_id,affiliations=scope
        result=dict(operator,role='reader',department_ids=[],write_department_ids=[],account_ids=operator.get('account_ids',[]),permission_sources=[])
        if not member_id:return result
        read=set();write=set();global_admin=False
        for group in self.groups():
            if not group['active'] or member_id not in group['member_ids']:continue
            for grant in group['grants']:
                role=grant['role'];ids=set(grant['department_ids']) & affiliations
                if role=='organization_admin':global_admin=True
                read.update(ids)
                if role=='department_admin':write.update(ids)
                result['permission_sources'].append(dict(group_id=group['id'],group_name=group['name'],role=role,department_ids=sorted(ids),organization=role=='organization_admin'))
        result.update(role='admin' if global_admin or write else 'reader',department_ids=None if global_admin else sorted(read),write_department_ids=None if global_admin else sorted(write))
        if global_admin:result.pop('department_ids',None)
        return result

    def view(self,config):
        bindings={r['operator']:dict(r) for r in self.db.execute('SELECT * FROM non1_access_bindings')}
        operators=[]
        for o in config['operators']:
            b=bindings.get(o['id']);effective=self.resolve(o)
            operators.append(dict(id=o['id'],member_id=b['member_id'] if b else None,version=b['version'] if b else 0,mapped=bool(b),identity_kind='oidc' if o.get('oidc_subject') else 'bearer',role=effective['role'],department_ids=effective.get('department_ids'),write_department_ids=effective.get('write_department_ids',effective.get('department_ids') if effective['role']=='admin' else []),sources=effective.get('permission_sources',[])))
        return dict(roles=ROLES,groups=self.groups(),operators=operators,history=[dict(r,detail=json.loads(r['detail'])) for r in self.db.execute("SELECT * FROM non1_audit WHERE action LIKE 'access.%' OR action='member.jobs.saved' ORDER BY id DESC LIMIT 50")])
