"""Local trusted-operator CLI; employees use separate scoped API credentials."""
import argparse
import asyncio
import json
import os
from pathlib import Path

from dios_sdk import TaskClient, WorkloadError
from .registry import Registry, RegistryError, check, digest


def load(path, *, private=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if private: check(info.st_uid == os.getuid() and not info.st_mode & 0o077, "PRIVATE_FILE_REQUIRED")
        raw = stream.read(262145)
    check(len(raw) <= 262144, "INPUT_TOO_LARGE")
    return raw


class Client:
    # TaskClient.download_object checks object_version before reading and verifies the digest.
    download_checks_version = True
    def __init__(self, config):
        token = load(config["token_file"], private=True).decode().strip()
        self.sdk = TaskClient(config["base_url"], token, required_contract="1")
        # Exposed only when supported; the SDK verifies ref, digest, count and span lengths.
        if hasattr(self.sdk, 'knowledge_excerpts'):
            self.knowledge_excerpts = lambda *args: asyncio.to_thread(self.sdk.knowledge_excerpts, *args)
    async def identity(self): return await asyncio.to_thread(self.sdk.identity)
    async def publish_file(self, data, **kwargs):
        return await asyncio.to_thread(self.sdk.publish_file, data, **kwargs)
    async def object_version(self, kind, object_id, version):
        return await asyncio.to_thread(self.sdk.object_version, kind, object_id, version)
    async def download_object(self, kind, object_id, version):
        return await asyncio.to_thread(self.sdk.download_object, kind, object_id, version)
    async def knowledge_index_target(self, ref):
        return await asyncio.to_thread(self.sdk.knowledge_index_target, ref)
    async def submit_knowledge_index(self, target, *, idempotency_key):
        return await asyncio.to_thread(self.sdk.submit_knowledge_index, target, idempotency_key=idempotency_key)
    async def knowledge_index_status(self, operation_id):
        return await asyncio.to_thread(self.sdk.knowledge_index_status, operation_id)
    async def knowledge_source(self, source_id): return await asyncio.to_thread(self.sdk.knowledge_source, source_id)
    async def knowledge_capabilities(self):
        caps = await asyncio.to_thread(self.sdk.knowledge_capabilities)
        if not hasattr(self.sdk, 'knowledge_index_target'):
            return dict(caps, operations=[op for op in caps.get('operations', []) if not op.startswith('index.')])
        return caps
    async def search_knowledge(self, query, *, limit=20): return await asyncio.to_thread(self.sdk.search_knowledge, query, limit=limit)
    async def inputs(self): return await asyncio.to_thread(self.sdk.inputs)
    async def profiles(self): return await asyncio.to_thread(self.sdk.profiles)
    async def runtime_contract(self): return await asyncio.to_thread(self.sdk.runtime_contract)
    async def submit(self, profile_id, sample_id, goal, *, input_payload=None, **kwargs):
        if input_payload is not None:
            return await asyncio.to_thread(self.sdk.submit_input, profile_id, input_payload, goal, **kwargs)
        return await asyncio.to_thread(self.sdk.submit, profile_id, sample_id, goal, **kwargs)
    async def get(self, run_id): return await asyncio.to_thread(self.sdk.get, run_id)
    async def cancel(self, run_id, *, expected_version):
        return await asyncio.to_thread(self.sdk.cancel, run_id, expected_version=expected_version)
    async def tools(self, run_id): return await asyncio.to_thread(self.sdk.tools, run_id)
    async def tool(self, run_id, invocation_id): return await asyncio.to_thread(self.sdk.tool, run_id, invocation_id)
    async def artifact(self, run_id, artifact_id): return await asyncio.to_thread(self.sdk.artifact, run_id, artifact_id)


class Admin:
    """DiOS SDK adapter. The application owns no DiOS catalog or database path."""
    def __init__(self, config, identity, registry=None):
        check(set(config)=={'base_url','token_file'}, 'ADMIN_API_CONFIGURATION_REQUIRED')
        self.identity=identity
        self.sdk=TaskClient(config['base_url'],load(config['token_file'],private=True).decode().strip(),required_contract='1')

    async def projection(self, pid):
        check(pid==self.identity['id'],'EMPLOYEE_IDENTITY_MISMATCH')
        value=await asyncio.to_thread(self.sdk.principal_policy,pid)
        check(value.get('principal_id')==pid and value.get('scope')==self.identity['scope'] and value.get('issuer')==self.identity['issuer'],'EMPLOYEE_IDENTITY_MISMATCH')
        return value

    async def apply(self, patch):
        check(patch['principal_id']==self.identity['id'] and set(patch['changes'])=={'enabled'},'INVALID_EMPLOYEE_LIFECYCLE_CHANGE')
        key='employee-state-'+digest([self.identity,patch])
        receipt=await asyncio.to_thread(self.sdk.set_principal_enabled,patch['principal_id'],patch['changes']['enabled'],
            expected_revision=patch['expected_revision'],expected_scope=self.identity['scope'],expected_issuer=self.identity['issuer'],idempotency_key=key)
        check(receipt.get('scope')==self.identity['scope'] and receipt.get('issuer')==self.identity['issuer'],'EMPLOYEE_IDENTITY_MISMATCH')
        return receipt


async def run(args):
    registry = Registry(args.state_dir)
    try:
        if args.action == "template":
            registry.template(args.template, args.template_version, json.loads(load(args.file)))
            return {"template":args.template,"version":args.template_version}
        if args.action == "draft":
            value = json.loads(load(args.file))
            return registry.revise(args.employee, args.template, args.template_version,
                value.get("overrides", {}), expected_version=args.expected_version, identity=value.get("identity"))
        if args.action == "show": return registry.history(args.employee)
        config = json.loads(load(args.config, private=True))
        if args.action == "disable":
            identity = json.loads(registry.get(args.employee)["identity"])
            return await registry.disable(args.employee, Admin(config["admin"], identity, registry), expected_version=args.expected_version)
        client = Client(config["employees"][args.employee])
        if args.action == "publish": return await registry.publish(args.employee, client, expected_version=args.expected_version)
        return await registry.submit(args.employee, args.work_type, args.sample, args.goal, args.key, client)
    finally: registry.close()


def main():
    parser = argparse.ArgumentParser(description="Independent workforce registry administration")
    parser.add_argument("--state-dir", required=True)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("template", "draft", "publish", "disable", "submit", "show"):
        command = commands.add_parser(name)
        if name != "template": command.add_argument("--employee", required=True)
        if name in ("template", "draft"):
            command.add_argument("--template", required=True); command.add_argument("--template-version", type=int, required=True)
            command.add_argument("--file", required=True)
        if name in ("draft", "publish", "disable"): command.add_argument("--expected-version", type=int, required=True)
        if name in ("publish", "disable", "submit"): command.add_argument("--config", required=True)
        if name == "submit":
            for flag in ("work-type", "sample", "goal", "key"): command.add_argument("--"+flag, required=True)
    args = parser.parse_args()
    try: print(json.dumps(asyncio.run(run(args)), ensure_ascii=False, indent=2)); return 0
    except (OSError, ValueError, KeyError, TypeError, TimeoutError, WorkloadError) as exc:
        code = str(exc) if isinstance(exc, RegistryError) else getattr(exc,"code","WORKFORCE_OPERATION_UNCONFIRMED")
        print(json.dumps({"error":code})); return 2


if __name__ == "__main__": raise SystemExit(main())
