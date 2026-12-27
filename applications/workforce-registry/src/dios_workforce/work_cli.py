"""Explicit human-operated business commands; no implicit approval or messages."""
import argparse
import asyncio
import json
from contextlib import closing
from pathlib import Path

from dios_sdk import WorkloadError
from .cli import Client, load
from .registry import Registry, RegistryError, check, principal
from .workitems import WorkItems
from .groups import WorkGroups
from .interventions import Interventions
from .compensations import Compensations


async def publication_check(item,accounts,*,identify=False):
    try:
        client=Client(accounts[item['account']]);sdk=client.sdk
        if not hasattr(sdk,'file_publication'):return dict(status='unsupported')
        value=await asyncio.to_thread(sdk.file_publication,idempotency_key=item['upload_id'])
        ref=value['ref'];descriptor=value['descriptor']
        if (ref['kind']!='file' or not ref['id'] or type(ref['version']) is not int or ref['version']<1 or
            type(value['lifecycle_revision']) is not int or value['lifecycle_revision']<0 or
            type(descriptor['size']) is not int or
            not isinstance(value['blockers'],list) or not value['created_by'].startswith('publisher:') or
            not descriptor['digest'].startswith('sha256:') or descriptor['size']<0):
            return dict(status='unconfirmed')
        status='remote_only'
        if 'object_ref' in item:
            if (ref!=item['object_ref'] or descriptor['digest']!='sha256:'+item['sha256'] or
                descriptor['size']!=item['size']):return dict(status='mismatch')
            status='matched'
        result=dict(status=status,object_ref=ref,digest=descriptor['digest'],size=descriptor['size'],
                    publisher=value['created_by'],revision=value['lifecycle_revision'],blockers=value['blockers'])
        if identify:result['principal']=principal(await client.identity())
        return result
    except (OSError,ValueError,KeyError,TypeError,AttributeError,WorkloadError):
        return dict(status='unconfirmed')


async def run(args):
    if args.action in ('unregistered-uploads','pause-upload','resume-upload'):
        from .document_lifecycle import unregistered_uploads,pending_upload,registration_hold
        if args.verify_config is None:return unregistered_uploads(args.state_dir)
        config=json.loads(load(args.verify_config,private=True))
        if Path(config['state_dir']).resolve()!=Path(args.state_dir).resolve():raise RegistryError('STATE_DIR_MISMATCH')
        if args.action!='unregistered-uploads':
            check((Path(args.state_dir)/'registry.sqlite').is_file(),'INVALID_STATE_PATH')
            with closing(Registry(args.state_dir)) as registry:
                item=pending_upload(registry,args.id)
            check(item,'UPLOAD_RECEIPT_REQUIRED')
            publication=await publication_check(item,config['accounts'],identify=True)
            check(publication['status']=='matched','PUBLICATION_NOT_VERIFIED')
            with closing(Registry(args.state_dir)) as registry:
                return registration_hold(registry,item,publication,release=args.hold_id if args.action=='resume-upload' else None)
        view=unregistered_uploads(args.state_dir,include_pending=True)
        for item in view['items']+view['pending']:
            item['publication']=await publication_check(item,config['accounts'])
        return view
    registry=Registry(args.state_dir)
    try:
        work=WorkItems(registry)
        if args.action=='show': return work.history(args.id)
        if args.action=='bind': return work.bind(args.id,args.employee,expected_version=args.expected_version)
        config=json.loads(load(args.config,private=True))
        if args.action=='dispatch':
            employee=work.get(args.id)['employee']
            return await work.dispatch(args.id,Client(config['employees'][employee]),expected_version=args.expected_version)
        client=Client(config['reviewers'][args.reviewer])
        if args.action=='plan-compensation':return await Compensations(work).plan(args.id,args.compensation,client,args.reason,args.key,expected_version=args.expected_version)
        if args.action=='confirm-compensation':return await Compensations(work).confirm(args.id,client,args.note,expected_version=args.expected_version)
        if args.action=='takeover':return await Interventions(work).takeover(args.id,client,Client(config['employees'][work.get(args.id)['employee']]),args.reason,args.key,expected_version=args.expected_version)
        if args.action=='reconcile-takeover':return await Interventions(work).reconcile(args.id,client,Client(config['employees'][work.get(args.id)['employee']]),expected_version=args.expected_version)
        if args.action=='sync-approvals':return await Interventions(work).sync_approvals(args.id,client,expected_version=args.expected_version,round_number=args.round,invocation_id=args.invocation)
        if args.action=='handback':
            employee=work.get(args.id)['employee']
            return await Interventions(work).handback(args.id,client,Client(config['employees'][employee]),args.goal,args.note,args.key,expected_version=args.expected_version)
        if args.action=='create-group':return await WorkGroups(work).create(args.id,args.title,args.goal,client)
        if args.action=='split':return await WorkGroups(work).split(args.id,args.children,client,expected_version=args.expected_version)
        if args.action=='collect':return await WorkGroups(work).collect(args.id,client,expected_version=args.expected_version)
        if args.action=='review-group':return await WorkGroups(work).confirm(args.id,client,args.decision,args.note,expected_version=args.expected_version)
        if args.action=='rework':
            employee=work.get(args.id)['employee']
            return await work.rework(args.id,client,Client(config['employees'][employee]),args.goal,args.key,
                expected_version=args.expected_version)
        if args.action=='create':
            return await work.create(args.id,args.title,args.work_type,args.sample,args.goal,client)
        if args.action=='observe': return await work.observe(args.id,client,expected_version=args.expected_version)
        return await work.confirm(args.id,client,args.decision,args.note,expected_version=args.expected_version)
    finally: registry.close()


def main():
    parser=argparse.ArgumentParser(description='Upper-platform WorkItem and human confirmation')
    parser.add_argument('--state-dir',required=True)
    commands=parser.add_subparsers(dest='action',required=True)
    inventory=commands.add_parser('unregistered-uploads',help='read-only inventory of pending uploads')
    inventory.add_argument('--verify-config',help='check publisher receipts with the private service configuration')
    for action in ('pause-upload','resume-upload'):
        update=commands.add_parser(action,help='change local registration of one verified pending upload')
        update.add_argument('--id',required=True)
        update.add_argument('--verify-config',required=True)
        if action=='resume-upload':update.add_argument('--hold-id',required=True)
    for action in ('create','bind','dispatch','observe','confirm','rework','show','create-group','split','collect','review-group','takeover','reconcile-takeover','handback','sync-approvals','plan-compensation','confirm-compensation'):
        command=commands.add_parser(action);command.add_argument('--id',required=True)
        if action not in ('create','create-group','show'): command.add_argument('--expected-version',required=True,type=int)
        if action not in ('bind','show'): command.add_argument('--config',required=True)
        if action in ('create','observe','confirm','rework','create-group','split','collect','review-group','takeover','reconcile-takeover','handback','sync-approvals','plan-compensation','confirm-compensation'): command.add_argument('--reviewer',required=True)
        if action=='create-group':
            command.add_argument('--title',required=True);command.add_argument('--goal',required=True)
        if action=='plan-compensation':
            for flag in ('compensation','reason','key'):command.add_argument('--'+flag,required=True)
        if action=='confirm-compensation':command.add_argument('--note',required=True)
        if action=='takeover':
            command.add_argument('--reason',required=True);command.add_argument('--key',required=True)
        if action=='handback':
            for flag in ('goal','note','key'):command.add_argument('--'+flag,required=True)
        if action=='sync-approvals':
            command.add_argument('--round',type=int);command.add_argument('--invocation')
        if action=='split':command.add_argument('--children',nargs='+',required=True)
        if action=='create':
            for flag in ('title','work-type','sample','goal'):command.add_argument('--'+flag,required=True)
        if action=='bind':command.add_argument('--employee',required=True)
        if action in ('confirm','review-group'):
            command.add_argument('--decision',choices=('accept','reject'),required=True)
            command.add_argument('--note',required=True)
        if action=='rework':
            command.add_argument('--goal',required=True)
            command.add_argument('--key',required=True,help='stable key for this rework request; reuse after an uncertain receipt')
    try:
        print(json.dumps(asyncio.run(run(parser.parse_args())),ensure_ascii=False,indent=2));return 0
    except (OSError,ValueError,KeyError,TypeError,TimeoutError,WorkloadError) as exc:
        code=str(exc) if isinstance(exc,RegistryError) else getattr(exc,'code','WORK_ITEM_OPERATION_UNCONFIRMED')
        print(json.dumps({'error':code}));return 2


if __name__=='__main__':raise SystemExit(main())
