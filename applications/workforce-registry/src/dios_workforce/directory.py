"""Reviewed SCIM imports into the single enterprise application directory."""
import json
import sqlite3
import time
from datetime import datetime
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid4, uuid5

from dios_directory.directory import DirectoryClient
from dios_directory.mapping import identifier
from .organization import Organization
from .registry import RegistryError, check, digest, encoded


def source_config(config, source):
    identifier(source)
    sources = config.get('directory_sources', {})
    check(source in sources, 'DIRECTORY_SOURCE_NOT_CONFIGURED')
    value = sources[source]
    check(isinstance(value, dict) and isinstance(value.get('department_groups'), list)
          and 0 < len(value['department_groups']) <= 500, 'INVALID_DIRECTORY_MAPPING')
    groups = value['department_groups']
    ids = [g.get('group_id') for g in groups if isinstance(g, dict)]
    check(len(ids) == len(groups) and all(isinstance(x, str) and x for x in ids)
          and len(set(ids)) == len(ids), 'INVALID_DIRECTORY_MAPPING')
    for group in groups:
        parent = group.get('parent_group_id')
        check(parent is None or parent in ids, 'INVALID_DIRECTORY_PARENT')
        seen = {group['group_id']}
        while parent:
            check(parent not in seen, 'DIRECTORY_DEPARTMENT_CYCLE')
            seen.add(parent)
            parent = next(g.get('parent_group_id') for g in groups if g['group_id'] == parent)
    return value


async def read_source(config, source):
    client = DirectoryClient(source_config(config, source))
    try:
        return await client.snapshot()
    finally:
        await client.close()


def local_id(source, kind, resource):
    return ('dept-' if kind == 'groups' else 'member-') + uuid5(NAMESPACE_URL, encoded([source, kind, resource])).hex


class Directory:
    def __init__(self, organization):
        self.o, self.db = organization, organization.db
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS non1_directory_sources(source TEXT PRIMARY KEY, endpoint TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS non1_directory_resources(
          source TEXT NOT NULL, kind TEXT NOT NULL, resource_id TEXT NOT NULL, payload TEXT NOT NULL,
          PRIMARY KEY(source,kind,resource_id));
        CREATE TABLE IF NOT EXISTS non1_directory_plans(
          id TEXT PRIMARY KEY, source TEXT NOT NULL, created_at REAL NOT NULL, status TEXT NOT NULL,
          configuration TEXT NOT NULL, input_digest TEXT NOT NULL, local_digest TEXT NOT NULL, payload TEXT NOT NULL);
        ''')

    def local_digest(self):
        return digest(dict(root=self.o.root(), departments=self.o.rows('departments'), members=self.o.rows('members'),
            assignments=self.o.rows('assignments'), employees=[dict(x) for x in self.db.execute('SELECT id,state FROM employees ORDER BY id')],
            ownership=[dict(x) for x in self.db.execute('SELECT * FROM non1_directory_ownership ORDER BY local_id')]))

    def records(self, source):
        return {(r['kind'], r['resource_id']): json.loads(r['payload']) for r in self.db.execute(
            'SELECT * FROM non1_directory_resources WHERE source=?', (source,))}

    def get(self, id):
        row = self.db.execute('SELECT * FROM non1_directory_plans WHERE id=?', (id,)).fetchone()
        check(row is not None, 'DIRECTORY_PLAN_NOT_FOUND')
        return dict(id=id, source=row['source'], created_at=row['created_at'], expires_at=row['created_at']+300,
                    status=row['status'], **json.loads(row['payload']))

    def history(self, source):
        return [dict(id=r['id'], created_at=r['created_at'], status=r['status']) for r in self.db.execute(
            'SELECT * FROM non1_directory_plans WHERE source=? ORDER BY rowid DESC LIMIT 20', (source,))]

    def prepare(self, source, cfg, snapshot):
        changes, conflicts, operations = [], [], []
        previous = self.records(source)
        current = {(kind, key): val for kind in ('users', 'groups') for key, val in snapshot[kind].items()}
        for key, old in previous.items():
            new = current.get(key)
            if new is None:
                conflicts.append(dict(resource=key[1], code='DIRECTORY_MISSING_RECORD'))
            elif old.get('lastModified') and new.get('lastModified'):
                try:
                    check(datetime.fromisoformat(new['lastModified'].replace('Z', '+00:00')) >=
                          datetime.fromisoformat(old['lastModified'].replace('Z', '+00:00')), 'DIRECTORY_OLDER_SOURCE_VERSION')
                except (ValueError, TypeError, RegistryError):
                    conflicts.append(dict(resource=key[1], code='DIRECTORY_OLDER_SOURCE_VERSION'))
        for (kind, key), value in current.items():
            old = previous.get((kind, key))
            if old != value:
                action = 'create' if old is None else 'disable' if kind == 'users' and old['active'] and not value['active'] else 'update'
                changes.append(dict(kind=kind, resource=key, name=value['name'], action=action,
                                    before=old, after=value))
        mapped = {g['group_id']:g for g in cfg['department_groups']}
        pending = list(mapped)
        ordered = []
        while pending:
            for gid in list(pending):
                if mapped[gid].get('parent_group_id') is None or mapped[gid]['parent_group_id'] in ordered:
                    ordered.append(gid);pending.remove(gid)
        for gid in ordered:
            g = snapshot['groups'].get(gid)
            if g is None:
                conflicts.append(dict(resource=gid, code='DIRECTORY_DEPARTMENT_GROUP_MISSING'));continue
            id = local_id(source, 'groups', gid)
            old = self.db.execute('SELECT * FROM non1_departments WHERE id=?', (id,)).fetchone()
            parent = mapped[gid].get('parent_group_id')
            value = dict(name=g['name'], parent_id=local_id(source,'groups',parent) if parent else None,
                         leader_id=old['leader_id'] if old else None, active=True, expected_version=old['version'] if old else 0)
            if not old and self.db.execute('SELECT 1 FROM non1_departments WHERE name=? AND parent_id IS ? AND deleted_at IS NULL',
                                         (value['name'],value['parent_id'])).fetchone():
                conflicts.append(dict(resource=gid,code='DIRECTORY_LOCAL_DEPARTMENT_CONFLICT'))
            operations.append(dict(kind='groups', resource=gid, id=id, exists=bool(old), value=value))
        for uid, user in snapshot['users'].items():
            id = local_id(source,'users',uid)
            old = self.db.execute('SELECT * FROM non1_members WHERE id=?',(id,)).fetchone()
            departments = [local_id(source,'groups',gid) for gid in mapped if uid in snapshot['groups'].get(gid,{}).get('members',[])]
            if not departments and cfg.get('default_department_id'): departments = [cfg['default_department_id']]
            if not departments and old and not user['active']:
                departments = [m['department_id'] for m in self.o.memberships(id)]
            if not departments:
                conflicts.append(dict(resource=uid, code='DIRECTORY_DEPARTMENT_MAPPING_REQUIRED'));continue
            affiliations = {m['department_id']:m['position'] for m in self.o.memberships(id)} if old else {}
            primary = old['department_id'] if old and old['department_id'] in departments else departments[0]
            value = dict(name=user['name'], department_id=primary, active=user['active'], expected_version=old['version'] if old else 0,
                         memberships=[dict(department_id=d,position=affiliations.get(d,'')) for d in departments])
            operations.append(dict(kind='users',resource=uid,id=id,exists=bool(old),value=value))
        for op in operations:
            table = 'departments' if op['kind']=='groups' else 'members'
            op['before'] = self.o.get(table,op['id']) if op['exists'] else None
        # Validate with the same domain methods as local organization editing, in an isolated copy.
        shadow = sqlite3.connect(':memory:');shadow.row_factory=sqlite3.Row
        try:
            o = Organization(SimpleNamespace(db=shadow));o.directory_write=True
            # Validate only organization dependencies; never copy task or artifact history.
            for table in ('non1_organization','non1_departments','non1_members','non1_memberships','non1_membership_jobs','non1_assignments','non1_directory_ownership'):
                columns=[r[1] for r in self.db.execute('PRAGMA table_info('+table+')')]
                shadow.executemany('INSERT INTO '+table+' ('+','.join(columns)+') VALUES ('+','.join('?' for _ in columns)+')',
                                   self.db.execute('SELECT '+','.join(columns)+' FROM '+table))
            shadow.execute('CREATE TABLE employees(id TEXT PRIMARY KEY,state TEXT)')
            shadow.executemany('INSERT INTO employees VALUES (?,?)',self.db.execute('SELECT id,state FROM employees'))
            shadow.commit()
            for op in operations:
                try:
                    self.write(o, source, op, 'directory-preview')
                    shadow.commit()
                except RegistryError as exc:
                    shadow.rollback()
                    conflicts.append(dict(resource=op['resource'],code=str(exc)))
        finally:shadow.close()
        return dict(changes=changes, conflicts=conflicts, operations=operations,
                    counts=dict(users=len(snapshot['users']),groups=len(snapshot['groups'])), capabilities=snapshot['capabilities'])

    @staticmethod
    def write(o, source, op, actor):
        value, id = op['value'], op['id']
        table = 'departments' if op['kind']=='groups' else 'members'
        if op['exists']:
            old = o.get(table,id)
            compare = dict(value);compare.pop('expected_version')
            existing = {k:old[k] for k in compare}
            if 'memberships' in existing:
                existing['memberships']=[{k:m[k] for k in ('department_id','position')} for m in old['memberships']]
                existing['memberships'].sort(key=lambda x:x['department_id'])
                compare['memberships']=sorted(compare['memberships'],key=lambda x:x['department_id'])
            if existing == compare:return
        method = o.save_department if table=='departments' else o.save_member
        method(value, actor, id if op['exists'] else None, new_id=id)
        o.db.execute('INSERT OR IGNORE INTO non1_directory_ownership VALUES (?,?,?,?)',(id,source,op['kind'],op['resource']))

    def preview(self, source, cfg, snapshot, actor):
        old = self.db.execute('SELECT endpoint FROM non1_directory_sources WHERE source=?',(source,)).fetchone()
        check(old is None or old[0]==cfg['base_url'].rstrip('/'), 'DIRECTORY_SOURCE_ENDPOINT_CHANGED')
        payload = self.prepare(source,cfg,snapshot)
        id = 'dir-'+uuid4().hex
        with self.db:
            self.db.execute('INSERT INTO non1_directory_plans VALUES (?,?,?,?,?,?,?,?)',
                (id,source,time.time(),'preview',digest(cfg),digest(snapshot),self.local_digest(),encoded(payload)))
            self.o.audit(actor,'directory.previewed',id,dict(source=source,counts=payload['counts'],conflicts=len(payload['conflicts'])))
        return self.get(id)

    def apply(self, id, cfg, snapshot, actor):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self.db.execute('SELECT * FROM non1_directory_plans WHERE id=?',(id,)).fetchone()
            check(row is not None,'DIRECTORY_PLAN_NOT_FOUND')
            if row['status']=='applied':return self.get(id)
            check(0<=time.time()-row['created_at']<=300,'DIRECTORY_PLAN_EXPIRED')
            check(row['configuration']==digest(cfg),'DIRECTORY_CONFIGURATION_CHANGED')
            check(row['input_digest']==digest(snapshot),'DIRECTORY_SOURCE_CHANGED')
            check(row['local_digest']==self.local_digest(),'DIRECTORY_LOCAL_CHANGED')
            payload = json.loads(row['payload']);check(not payload['conflicts'],'DIRECTORY_CONFLICTS_REQUIRE_REVIEW')
            source=row['source']
            latest=self.db.execute('SELECT id FROM non1_directory_plans WHERE source=? ORDER BY rowid DESC LIMIT 1',(source,)).fetchone()[0]
            check(latest==id,'DIRECTORY_PLAN_SUPERSEDED')
            self.o.directory_write=True
            try:
                for op in payload['operations']:self.write(self.o,source,op,actor)
            finally:self.o.directory_write=False
            for kind in ('users','groups'):
                for key,value in snapshot[kind].items():
                    self.db.execute('INSERT OR REPLACE INTO non1_directory_resources VALUES (?,?,?,?)',(source,kind,key,encoded(value)))
            self.db.execute('INSERT OR IGNORE INTO non1_directory_sources VALUES (?,?)',(source,cfg['base_url'].rstrip('/')))
            self.db.execute("UPDATE non1_directory_plans SET status='applied' WHERE id=?",(id,))
            self.o.audit(actor,'directory.applied',id,dict(source=source,changes=len(payload['changes'])))
        return self.get(id)
