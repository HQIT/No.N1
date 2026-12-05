"""No.N1 organization references; no organization semantics enter DiOS."""
import json
from contextlib import contextmanager
from uuid import uuid4
from .registry import check, encoded

class Organization:
    def __init__(self, registry):
        self.r = registry
        self.db = registry.db
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS non1_directory_ownership (
          local_id TEXT PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL, resource_id TEXT NOT NULL,
          UNIQUE(source,kind,resource_id));
        CREATE TABLE IF NOT EXISTS non1_organization (
          singleton INTEGER PRIMARY KEY CHECK(singleton=1), id TEXT NOT NULL UNIQUE,
          name TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS non1_departments (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, parent_id TEXT, leader_id TEXT,
          active INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS non1_members (
          id TEXT PRIMARY KEY, name TEXT NOT NULL, department_id TEXT NOT NULL,
          active INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS non1_memberships (
          member_id TEXT NOT NULL, department_id TEXT NOT NULL, position TEXT NOT NULL DEFAULT '',
          PRIMARY KEY(member_id,department_id));
        CREATE TABLE IF NOT EXISTS non1_membership_jobs (
          member_id TEXT NOT NULL, department_id TEXT NOT NULL, job_id TEXT,
          PRIMARY KEY(member_id,department_id));
        CREATE TABLE IF NOT EXISTS non1_assignments (
          employee TEXT PRIMARY KEY, department_id TEXT NOT NULL, owner_id TEXT NOT NULL, account TEXT UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS non1_employee_drafts (
          employee TEXT PRIMARY KEY, key TEXT NOT NULL UNIQUE, definition TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS non1_requests (
          key TEXT PRIMARY KEY, employee TEXT NOT NULL, revision INTEGER NOT NULL,
          kind TEXT NOT NULL, request TEXT NOT NULL, run_id TEXT, observation TEXT, observed_at REAL);
        CREATE TABLE IF NOT EXISTS non1_activation_checks (employee TEXT PRIMARY KEY, min_request_rowid INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS non1_audit (
          id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, action TEXT NOT NULL,
          resource TEXT NOT NULL, detail TEXT NOT NULL, at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        """)

        # Additive migration preserves existing IDs, assignments and audit history.
        for table in ('departments', 'members'):
            name = 'non1_' + table
            if 'deleted_at' not in {r[1] for r in self.db.execute('PRAGMA table_info(' + name + ')')}:
                self.db.execute('ALTER TABLE ' + name + ' ADD COLUMN deleted_at TEXT')
        if 'deleted_at' not in {r[1] for r in self.db.execute('PRAGMA table_info(non1_employee_drafts)')}:
            self.db.execute('ALTER TABLE non1_employee_drafts ADD COLUMN deleted_at TEXT')
        # Preserve stable member IDs; legacy department_id remains the primary affiliation.
        self.db.execute("INSERT OR IGNORE INTO non1_memberships(member_id,department_id) SELECT id,department_id FROM non1_members")
        self.db.commit()

    @contextmanager
    def transaction(self):
        if self.db.in_transaction:
            yield
        else:
            with self.db:
                yield

    def require_local(self, id):
        if not getattr(self, 'directory_write', False):
            check(not self.db.execute('SELECT 1 FROM non1_directory_ownership WHERE local_id=?', (id,)).fetchone(),
                  'DIRECTORY_MANAGED_FIELD')

    def memberships(self, member):
        return [dict(r) for r in self.db.execute('SELECT m.department_id,m.position,j.job_id FROM non1_memberships m LEFT JOIN non1_membership_jobs j ON j.member_id=m.member_id AND j.department_id=m.department_id WHERE m.member_id=? ORDER BY m.rowid',(member,))]

    def member_view(self, row):
        return dict(row,memberships=[dict(m,is_primary=m['department_id']==row['department_id']) for m in self.memberships(row['id'])])

    def root(self, configured_name=None):
        # Explicit deployment configuration imports once; an empty installation stays unset.
        if configured_name and configured_name.strip():
            with self.db:
                cursor = self.db.execute(
                    'INSERT OR IGNORE INTO non1_organization(singleton,id,name) VALUES (1,?,?)',
                    ('org-'+uuid4().hex, configured_name.strip()))
                if cursor.rowcount:
                    self.audit('deployment', 'organization.initialized', self.root()['id'],
                               dict(source='deployment-config'))
        row = self.db.execute('SELECT id,name,version FROM non1_organization WHERE singleton=1').fetchone()
        return dict(row) if row else None

    def save_root(self, name, expected_version, actor):
        # One database row and one write transaction prevent two initializers from winning.
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            old = self.root()
            check(expected_version == (old['version'] if old else 0), 'ORGANIZATION_VERSION_CONFLICT')
            if old:
                self.db.execute('UPDATE non1_organization SET name=?,version=version+1 WHERE singleton=1', (name,))
            else:
                self.db.execute('INSERT INTO non1_organization(singleton,id,name) VALUES (1,?,?)',
                                ('org-'+uuid4().hex, name))
            result = self.root()
            self.audit(actor, 'organization.updated' if old else 'organization.initialized', result['id'],
                       dict(name=name, expected_version=expected_version))
        return result

    def audit(self, actor, action, resource, detail):
        self.db.execute('INSERT INTO non1_audit(actor,action,resource,detail) VALUES (?,?,?,?)',
                        (actor, action, resource, encoded(detail)))

    def rows(self, table):
        check(table in ('departments','members','assignments'), 'INVALID_COLLECTION')
        rows=[dict(r) for r in self.db.execute('SELECT * FROM non1_'+table+' ORDER BY rowid')]
        return [self.member_view(r) for r in rows] if table=='members' else rows

    def get(self, table, id):
        check(table in ('departments','members'), 'INVALID_COLLECTION')
        row=self.db.execute('SELECT * FROM non1_'+table+' WHERE id=?',(id,)).fetchone()
        check(row is not None, 'ORGANIZATION_OBJECT_NOT_FOUND')
        return self.member_view(dict(row)) if table=='members' else dict(row)

    def active(self, table, id):
        row=self.get(table,id);check(not row['deleted_at'], 'ORGANIZATION_OBJECT_DELETED');check(row['active'], 'ORGANIZATION_OBJECT_INACTIVE');return row

    def assignment(self, employee):
        row=self.db.execute('SELECT * FROM non1_assignments WHERE employee=?',(employee,)).fetchone()
        check(row is not None, 'EMPLOYEE_NOT_MANAGED');return dict(row)

    def eligible(self, employee):
        row=self.assignment(employee)
        self.active('departments', row['department_id'])
        check(self.r.get(employee)['state'] != 'deleted', 'EMPLOYEE_DELETED')
        return row

    def save_department(self, value, actor, id=None, *, new_id=None):
        if id:self.require_local(id)
        parent=value.get('parent_id');leader=value.get('leader_id')
        if parent:
            self.active('departments',parent)
            current=parent
            while current:
                check(current != id, 'DEPARTMENT_CYCLE')
                current=self.get('departments',current)['parent_id']
        if leader:self.active('members',leader)
        with self.transaction():
            if id:
                old=self.get('departments',id)
                check(not old['deleted_at'],'ORGANIZATION_OBJECT_DELETED')
                check(old['version']==value['expected_version'],'ORGANIZATION_VERSION_CONFLICT')
                if not value['active']:
                    check(not self.db.execute('SELECT 1 FROM non1_memberships a JOIN non1_members m ON m.id=a.member_id WHERE a.department_id=? AND m.active=1 AND m.deleted_at IS NULL',(id,)).fetchone(),'DEPARTMENT_IN_USE')
                    for table,field in [('departments','parent_id'),('members','department_id')]:
                        check(not self.db.execute('SELECT 1 FROM non1_'+table+' WHERE '+field+'=? AND active=1',(id,)).fetchone(),'DEPARTMENT_IN_USE')
                    check(not self.db.execute("SELECT 1 FROM non1_assignments a JOIN employees e ON e.id=a.employee WHERE a.department_id=? AND e.state!='disabled'",(id,)).fetchone(),'DEPARTMENT_IN_USE')
                self.db.execute('UPDATE non1_departments SET name=?,parent_id=?,leader_id=?,active=?,version=version+1 WHERE id=?',
                    (value['name'],parent,leader,value['active'],id))
            else:
                check(value['expected_version']==0,'ORGANIZATION_VERSION_CONFLICT')
                id=new_id or 'dept-'+uuid4().hex
                self.db.execute('INSERT INTO non1_departments(id,name,parent_id,leader_id,active) VALUES (?,?,?,?,?)',(id,value['name'],parent,leader,value['active']))
            self.audit(actor,'department.saved',id,value)
        return self.get('departments',id)

    def save_member(self,value,actor,id=None, *, new_id=None):
        if id:self.require_local(id)
        old=self.get('members',id) if id else None
        primary=value['department_id']
        memberships=value.get('memberships')
        if memberships is None:
            memberships=[dict(department_id=primary,position='')]
            if old:
                memberships += [dict(department_id=m['department_id'],position=m['position']) for m in old['memberships'] if m['department_id'] not in (old['department_id'],primary)]
                memberships[0]['position']=next((m['position'] for m in old['memberships'] if m['department_id']==primary),'')
        ids=[m['department_id'] for m in memberships]
        check(primary in ids and len(set(ids))==len(ids),'INVALID_MEMBERSHIPS')
        for department in ids:self.active('departments',department)
        with self.transaction():
            if old:
                check(not old['deleted_at'],'ORGANIZATION_OBJECT_DELETED')
                check(old['version']==value['expected_version'],'ORGANIZATION_VERSION_CONFLICT')
                removed={m['department_id'] for m in old['memberships']}-set(ids)
                for department in removed:
                    check(not self.db.execute("SELECT 1 FROM non1_assignments a JOIN employees e ON e.id=a.employee WHERE a.owner_id=? AND a.department_id=? AND e.state!='disabled'",(id,department)).fetchone(),'MEMBERSHIP_EXECUTION_IN_USE')
                    check(not self.db.execute('SELECT 1 FROM non1_departments WHERE id=? AND leader_id=? AND deleted_at IS NULL',(department,id)).fetchone(),'LEADER_IN_USE')
                if not value['active']:
                    check(not self.db.execute("SELECT 1 FROM non1_assignments a JOIN employees e ON e.id=a.employee WHERE a.owner_id=? AND e.state!='disabled'",(id,)).fetchone(),'OWNER_IN_USE')
                    check(not self.db.execute('SELECT 1 FROM non1_departments WHERE leader_id=? AND active=1',(id,)).fetchone(),'LEADER_IN_USE')
                self.db.execute('UPDATE non1_members SET name=?,department_id=?,active=?,version=version+1 WHERE id=?',(value['name'],primary,value['active'],id))
            else:
                check(value['expected_version']==0,'ORGANIZATION_VERSION_CONFLICT')
                id=new_id or 'member-'+uuid4().hex
                self.db.execute('INSERT INTO non1_members(id,name,department_id,active) VALUES (?,?,?,?)',(id,value['name'],primary,value['active']))
            self.db.execute('DELETE FROM non1_memberships WHERE member_id=?',(id,))
            self.db.executemany('INSERT INTO non1_memberships VALUES (?,?,?)',[(id,m['department_id'],m.get('position','')) for m in memberships])
            self.db.execute('DELETE FROM non1_membership_jobs WHERE member_id=? AND department_id NOT IN (SELECT department_id FROM non1_memberships WHERE member_id=?)',(id,id))
            self.audit(actor,'member.saved',id,dict(value,memberships=memberships))
        return self.get('members',id)

    def delete(self, table, id, version, actor):
        self.require_local(id)
        check(table in ('departments', 'members'), 'INVALID_COLLECTION')
        with self.db:
            row = self.get(table, id)
            check(row['version'] == version, 'ORGANIZATION_VERSION_CONFLICT')
            check(not row['deleted_at'], 'ORGANIZATION_OBJECT_DELETED')
            if table == 'departments':
                check(not self.db.execute('SELECT 1 FROM non1_memberships a JOIN non1_members m ON m.id=a.member_id WHERE a.department_id=? AND m.deleted_at IS NULL',(id,)).fetchone(),'DEPARTMENT_DELETE_REFERENCED')
                for child, field in [('departments', 'parent_id'), ('members', 'department_id')]:
                    check(not self.db.execute('SELECT 1 FROM non1_' + child + ' WHERE ' + field + '=? AND deleted_at IS NULL', (id,)).fetchone(), 'DEPARTMENT_DELETE_REFERENCED')
                check(not self.db.execute('SELECT 1 FROM non1_assignments WHERE department_id=?', (id,)).fetchone(), 'DEPARTMENT_DELETE_REFERENCED')
            else:
                check(not self.db.execute('SELECT 1 FROM non1_assignments WHERE owner_id=?', (id,)).fetchone(), 'MEMBER_DELETE_REFERENCED')
                check(not self.db.execute('SELECT 1 FROM non1_departments WHERE leader_id=? AND deleted_at IS NULL', (id,)).fetchone(), 'MEMBER_DELETE_REFERENCED')
            self.db.execute('UPDATE non1_' + table + ' SET deleted_at=CURRENT_TIMESTAMP,active=0,version=version+1 WHERE id=?', (id,))
            self.audit(actor, table + '.deleted', id, dict(expected_version=version))
        return self.get(table, id)

    def restore(self, table, id, version, actor):
        self.require_local(id)
        check(table in ('departments', 'members'), 'INVALID_COLLECTION')
        with self.db:
            row = self.get(table, id)
            check(row['version'] == version, 'ORGANIZATION_VERSION_CONFLICT')
            check(bool(row['deleted_at']), 'ORGANIZATION_OBJECT_NOT_DELETED')
            parent = row['parent_id'] if table == 'departments' else row['department_id']
            if parent:self.active('departments', parent)
            if table=='members':
                for m in self.memberships(id):self.active('departments',m['department_id'])
            # Restore as inactive; enabling and any execution authority stay explicit.
            extra = ',leader_id=NULL' if table == 'departments' else ''
            self.db.execute('UPDATE non1_' + table + ' SET deleted_at=NULL,active=0,version=version+1' + extra + ' WHERE id=?', (id,))
            self.audit(actor, table + '.restored', id, dict(expected_version=version))
        return self.get(table, id)

    def employee_draft(self, id):
        row=self.db.execute('SELECT * FROM non1_employee_drafts WHERE employee=?',(id,)).fetchone()
        return dict(id=row['employee'],key=row['key'],version=row['version'],state='deleted' if row['deleted_at'] else 'preparing',deleted_at=row['deleted_at'],**json.loads(row['definition'])) if row else None

    def employee_drafts(self):
        return [self.employee_draft(r[0]) for r in self.db.execute('SELECT employee FROM non1_employee_drafts WHERE employee NOT IN (SELECT id FROM employees) ORDER BY rowid')]

    def save_employee_draft(self, id, value, actor):
        old=self.employee_draft(id)
        check(not old or not old['deleted_at'],'EMPLOYEE_DELETED')
        content={k:v for k,v in value.items() if k not in ('key','expected_version')}
        with self.db:
            check(not self.db.execute('SELECT 1 FROM employees WHERE id=?',(id,)).fetchone(),'EMPLOYEE_ALREADY_BOUND')
            if old and old['key']==value['key'] and {k:old[k] for k in content}==content:
                return old
            check(value['expected_version']==(old['version'] if old else 0),'EMPLOYEE_VERSION_CONFLICT')
            if old:self.db.execute('UPDATE non1_employee_drafts SET definition=?,version=version+1 WHERE employee=?',(encoded(content),id))
            else:self.db.execute('INSERT INTO non1_employee_drafts(employee,key,definition) VALUES (?,?,?)',(id,value['key'],encoded(content)))
            self.audit(actor,'employee.draft-saved',id,content)
        return self.employee_draft(id)

    def employees(self):
        result=[]
        for a in self.rows('assignments'):
            e=self.r.get(a['employee'])
            source=self.db.execute('SELECT template FROM revisions WHERE employee=? AND revision=?',(e['id'],e['draft'])).fetchone()
            result.append(dict(e, assignment=a, definition=self.r.revision(e['id'],e['draft']),source_template=json.loads(source[0])))
        return result

    def work_filter(self, employees):
        if employees is None:return '', []
        return ' WHERE employee IN ('+','.join('?' for _ in employees)+')', employees

    def work_count(self, employees=None):
        where,params=self.work_filter(employees)
        return self.db.execute('SELECT count(*) FROM non1_requests'+where,params).fetchone()[0]

    def work(self, employees=None):
        where,params=self.work_filter(employees)
        rows=self.db.execute('SELECT * FROM non1_requests'+where+' ORDER BY rowid DESC LIMIT 100',params).fetchall()
        result=[]
        for row in rows:
            observation=json.loads(row['observation']) if row['observation'] else {}
            request=json.loads(row['request'])
            result.append(dict(key=row['key'],employee=row['employee'],revision=row['revision'],
                kind=row['kind'],run_id=row['run_id'],goal=request.get('goal',''),
                state=observation.get('state','unconfirmed'),observed_at=row['observed_at']))
        return result
