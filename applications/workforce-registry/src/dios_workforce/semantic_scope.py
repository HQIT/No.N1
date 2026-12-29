"""Resolve a work's published materials under the authenticated registry lock."""

import asyncio
import json

from .access import Access, AccessDenied
from .authorization import Authorization
from .knowledge import Knowledge
from .knowledge_citations import table
from .knowledge_index import latest, observed, validate, work_sources
from .registry import check, digest, principal
from .work_api import Board


def participants(organization, operators):
    auth = Authorization(organization)

    def participant(operator_id, *, recorded=False, optional=False):
        if recorded:
            operator_id = operator_id.partition(":")[2]
        operator = next((x for x in operators if x["id"] == operator_id and x.get("enabled", True)), None)
        member = operator and auth.member_scope(operator)
        if not member or not member[0]:
            if optional:
                return None
            raise AccessDenied("MEMBER_SCOPE_CHANGED")
        binding = auth.db.execute(
            "SELECT version FROM non1_access_bindings WHERE operator=?", (operator_id,)
        ).fetchone()
        grants = sorted(
            (g["id"], g["version"], g["grant_version"])
            for g in auth.groups()
            if g["active"] and member[0] in g["member_ids"]
        )
        actor = digest([member[0], binding["version"], grants]) + ":" + operator_id
        return actor, member[0], Access(auth.resolve(operator))

    return participant


def evidence(r, work_id, work, members):
    table(r)
    expected = {source["source_id"]: source for source, _, _ in members}
    calls = {}
    for row in r.db.execute(
        "SELECT * FROM non1_work_citations WHERE work_id=? AND round_number=? ORDER BY recorded_at DESC",
        (work_id, work["round_number"]),
    ):
        payload = json.loads(row["payload"])
        source = expected.get(row["source_id"])
        if (
            source
            and payload["run_id"] == work["run_id"]
            and payload["employee_id"] == work["employee"]
            and all(
                payload.get(key) == source[key]
                for key in ("source_id", "object_ref", "source_revision", "generation_id")
            )
        ):
            calls.setdefault(row["invocation_id"], set()).add(row["source_id"])
    return next((key for key, ids in calls.items() if ids == expected.keys()), None)


async def resolve(r, organization, access, work_id, client, department, *, require_write, activating, permit=None):
    if permit:
        check(require_write and permit["work"] == work_id and permit["department"] == department
              and permit["actor"] and permit["revision"] and permit["operation"] and permit["request"]
              and permit["action"] in {"decide", "supervise", "share", "approve", "publish", "revoke"},
              "INVALID_SEMANTIC_PERMIT")
        activating = True
    if not access.allows(department) or (require_write and not permit and not access.can_manage(department)):
        raise AccessDenied("DEPARTMENT_ACCESS_DENIED")
    board = Board(r, organization, access)
    work = board.get(work_id)
    metadata = board.metadata(work_id)
    check(
        metadata
        and metadata["department_id"] == department
        and work["run_id"]
        and work["state"] not in ("cancelled", "execution_failed"),
        "WORK_EXECUTION_REQUIRED",
    )
    employee = r.get(work["employee"])
    check(
        employee["state"] == "active" and employee["active"] == work["employee_revision"],
        "EMPLOYEE_PUBLICATION_CHANGED",
    )
    assignment = organization.eligible(work["employee"])
    check(assignment["department_id"] == department, "WORK_DEPARTMENT_MISMATCH")
    k = Knowledge(r, organization, access)
    account = assignment["account"]
    runtime = client(account)
    identity = principal(await runtime.identity())
    check(identity == json.loads(employee["identity"]), "EMPLOYEE_IDENTITY_MISMATCH")
    context = digest(
        [
            department,
            work_id,
            work["run_id"],
            work["employee"],
            employee["version"],
            work["employee_revision"],
            assignment,
            identity,
        ]
    )
    members = []
    for source, row, ref, account_id in await work_sources(k, work, department, runtime, with_bindings=True):
        check(account_id == account, "KNOWLEDGE_VIEW_CHANGED")
        status = observed(latest(r, ref["id"], account))
        check(status and status["state"] == "published", "KNOWLEDGE_NOT_INDEXED")
        validate(status, status["target"], None)
        signature = digest([context, row["id"], row["version"], row["space_id"], ref])
        members.append((source, status, signature))
    invocation = evidence(r, work_id, work, members) if activating else None
    check(not activating or invocation, "WORK_EVIDENCE_REQUIRED")
    return {
        "invocation": invocation,
        "permit": permit,
        "work": work_id,
        "run": work["run_id"],
        "identity": identity,
        "account": account,
        "members": members,
    }


def identity_snapshot(o, operators, keys, department, external):
    """Only server-bound employees in the work department may participate."""
    from .external_access import external_scope

    auth = Authorization(o)
    result = {}
    for operator in operators:
        key = operator["id"]
        if key not in keys or not operator.get('enabled', True) or not operator.get('oidc_subject'):
            continue
        try:
            scope = external_scope(auth, operator)
        except AccessDenied:
            continue
        if department not in scope[1]:
            continue
        member = scope[0]
        row = auth.db.execute("SELECT version FROM non1_access_bindings WHERE operator=?", (key,)).fetchone()
        if not external and not Access(auth.resolve(operator)).allows(department):
            continue
        result[key] = (member, operator['oidc_subject'], row['version'], o.get('members',member)['version'],
                       o.get('departments',department)['version'])
    return result


async def work_participants(snapshot, operators, issuer, department, external, organization=None):
    from .external_access import semantic_proof

    result = {}
    local = participants(organization,operators) if not external else None
    limit = asyncio.Semaphore(4)

    async def check_operator(operator):
        key = operator['id']
        member, subject, *_ = snapshot[key]
        async with limit:
            proof = (await semantic_proof(external, issuer, operator, department)
                     if external else local(key)[0])
        if proof:
            result[key] = dict(person=member, subject=subject, groups=sorted({row[0] for row in proof if row[0]}) if external else [],
                               version=digest([issuer, department, snapshot[key], proof]))

    await asyncio.gather(*(check_operator(op) for op in operators if op['id'] in snapshot))
    return result
