"""No.N1 role and explicit department scope; never an execution grant."""
from .registry import check


class AccessDenied(Exception):
    pass


class Access:
    def __init__(self, operator):
        self.role = operator['role']
        self.departments = operator.get('department_ids')
        self.accounts = operator.get('account_ids')
        for values in (self.departments, self.accounts):
            check(values is None or (isinstance(values, list) and len(values) <= 500
                and all(isinstance(x, str) and x for x in values)
                and len(set(values)) == len(values)), 'INVALID_OPERATOR_SCOPE')
        # Explicit null must not silently grant organization-wide access.
        for key in ('department_ids', 'account_ids'):
            check(key not in operator or operator[key] is not None, 'INVALID_OPERATOR_SCOPE')

    @property
    def manage_hierarchy(self):
        return self.role == 'admin' and self.departments is None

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

    def require_member(self, organization, member):
        row = organization.db.execute('SELECT department_id FROM non1_members WHERE id=?', (member,)).fetchone()
        if self.departments is not None and (row is None or not self.allows(row['department_id'])):
            raise AccessDenied('DEPARTMENT_ACCESS_DENIED')

    def require_member_write(self, organization, member):
        self.require_member(organization, member)
        # A shared owner/lead can affect employees or departments outside the editor's scope.
        for row in organization.db.execute('SELECT department_id FROM non1_assignments WHERE owner_id=? UNION SELECT id FROM non1_departments WHERE leader_id=?', (member, member)):
            self.require_department(row[0])

    def available_accounts(self, accounts):
        if self.role != 'admin': return []
        allowed = self.accounts if self.accounts is not None else ([] if self.departments is not None else accounts)
        return [x for x in accounts if x in allowed]

    def require_account(self, account, accounts):
        if account not in self.available_accounts(accounts): raise AccessDenied('ACCOUNT_ACCESS_DENIED')
