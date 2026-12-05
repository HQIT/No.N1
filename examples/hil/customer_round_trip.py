"""Customer-side HIL example over public No.N+1 HTTP APIs; no UI or workflow engine."""
import argparse
import json
from pathlib import Path
import time
import httpx


def run(url,token,work_id,reason,note,goal,key,dispatch=False):
    with httpx.Client(base_url=url.rstrip('/')+'/api/v1',headers={'Authorization':'Bearer '+token},timeout=30,follow_redirects=False) as c:
        def call(method,path,body=None):
            response=c.request(method,path,json=body);response.raise_for_status();return response.json()
        path='/work-items/'+work_id
        current=call('GET',path+'/interventions')['work_item']
        result=call('POST',path+'/takeover',dict(expected_version=current['version'],key=key,reason=reason))
        deadline=time.monotonic()+60
        while result['work_item']['state']=='takeover_pending' and time.monotonic()<deadline:
            time.sleep(1)
            result=call('POST',path+'/takeover/reconcile',dict(expected_version=result['work_item']['version']))
        if result['work_item']['state']!='human_owned':return result
        result=call('POST',path+'/handback',dict(expected_version=result['work_item']['version'],key=key+'-reply',goal=goal,note=note))
        if dispatch:
            result=call('POST',path+'/dispatch',dict(expected_version=result['work_item']['version']))
        return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('url','token-file','work-id','reason','note','goal','key'):parser.add_argument('--'+name,required=True)
    parser.add_argument('--dispatch',action='store_true',help='Explicitly dispatch the new round after the reply')
    args=parser.parse_args()
    print(json.dumps(run(args.url,Path(args.token_file).read_text().strip(),args.work_id,args.reason,args.note,args.goal,args.key,args.dispatch),ensure_ascii=False,indent=2))
