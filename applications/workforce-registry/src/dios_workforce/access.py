"""No.N1 role and explicit department scope; never an execution grant."""
from .registry import check


class AccessDenied(Exception):
    pass


class Access:
    def __init__(self, operator, *, write=False):
        self.role = operator['role']
        self.departments = operator.get('department_ids')
        self.accounts = operator.get('account_ids')
        self.write_departments = operator.get('write_department_ids',self.departments if self.role=='admin' else [])
        self.sources = operator.get('permission_sources',[])
        if write:self.departments=self.write_departments
        for values in (self.departments, self.accounts):
            check(values is None or (isinstance(values, list) and len(values) <= 500
                and all(isinstance(x, str) and x for x in values)
                and len(set(values)) == len(values)), 'INVALID_OPERATOR_SCOPE')
        # Explicit null must not silently grant organization-wide access.
        for key in ('department_ids', 'account_ids'):
            check(key not in operator or operator[key] is not None, 'INVALID_OPERATOR_SCOPE')

    @property
    def manage_hierarchy(self):
        return self.role == 'admin' and self.write_departments is None

    def can_manage(self, department):
        return self.role=='admin' and (self.write_departments is None or department in self.write_departments)

    def allows(self, department):
        return self.departments is None or department in self.departments

    def require_department(self, department):
        if not self.allows(department): raise AccessDenied('DEPARTMENT_ACCESS_DENIED')

    def require_hierarchy(self):
        if not self.manage_hierarchy: raise AccessDenied('ORGANIZATION_ADMIN_REQUIRED')

    def require_employee(self, organization, employee):
        # Unknown IDs and inaccessible IDs have the same response for scoped users.
        row = organization.db.execute('SELECT department_id FROM non1_assignments WHERE employee=?', (employee,)).fetchone()
        if self.departments is not None and (row is None or not self.allows(row['department_id'])):
            raise AccessDenied('DEPARTMENT_ACCESS_DENIED')

    def visible_member(self, row):
        return any(self.allows(m['department_id']) for m in row['memberships'])

    def require_member(self, organization, member):
        if self.departments is not None and not any(self.allows(m['department_id']) for m in organization.memberships(member)):
            raise AccessDenied('DEPARTMENT_ACCESS_DENIED')

    def require_member_write(self, organization, member):
        self.require_member(organization, member)
        for m in organization.memberships(member):
            if not self.can_manage(m['department_id']):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')
        # Global edits affect every affiliation and employee/lead reference.
        for row in organization.db.execute('SELECT department_id FROM non1_assignments WHERE owner_id=? UNION SELECT id FROM non1_departments WHERE leader_id=?', (member, member)):
            if not self.can_manage(row[0]):raise AccessDenied('DEPARTMENT_ACCESS_DENIED')

    def member_view(self, organization, member):
        visible=[m for m in member['memberships'] if self.allows(m['department_id'])]
        can_edit=self.role=='admin'
        try:self.require_member_write(organization,member['id'])
        except AccessDenied:can_edit=False
        primary=member['department_id'] if self.allows(member['department_id']) else None
        return dict(member,memberships=visible,primary_department_id=primary,
                    department_id=primary or visible[0]['department_id'],can_edit=can_edit,can_assign_jobs=can_edit)

    def available_accounts(self, accounts):
        if self.role != 'admin': return []
        allowed = self.accounts if self.accounts is not None else ([] if self.departments is not None else accounts)
        return [x for x in accounts if x in allowed]

    def require_account(self, account, accounts):
        if account not in self.available_accounts(accounts): raise AccessDenied('ACCOUNT_ACCESS_DENIED')
