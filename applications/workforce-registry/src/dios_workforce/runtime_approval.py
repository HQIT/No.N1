"""Adapter for the public DiOS tool approval endpoint; no runtime internals."""
import httpx
from urllib.parse import quote
from dios_sdk.tasks import ApiError, TransportError
from .cli import Client, load


class ApprovalClient(Client):
    def __init__(self, config, approver_token_file):
        super().__init__(config)  # SDK validates endpoint and bearer configuration.
        self.url=config['base_url'].rstrip('/')+'/api/os/runtime'
        self.token_file=config['token_file']
        self.approver_token_file=approver_token_file

    async def decide(self, run_id, invocation_id, expected_version, decision, reason):
        headers={'Authorization':'Bearer '+load(self.token_file,private=True).decode().strip(),
                 'X-DiOS-Approver-Token':load(self.approver_token_file,private=True).decode().strip()}
        url=self.url+'/runs/'+quote(run_id,safe='')+'/tools/'+quote(invocation_id,safe='')+'/approval'
        try:
            async with httpx.AsyncClient(timeout=30,follow_redirects=False) as http:
                async with http.stream('POST',url,headers=headers,json=dict(expected_version=expected_version,decision=decision,reason=reason)) as response:
                    raw=bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw)>1024*1024:raise TransportError(ambiguous=True)
                    import json
                    try:value=json.loads(raw)
                    except (ValueError,UnicodeError):raise TransportError(ambiguous=True)
                    if response.status_code!=200:
                        code=value.get('detail',value.get('error','APPROVAL_UPSTREAM_ERROR')) if isinstance(value,dict) else 'APPROVAL_UPSTREAM_ERROR'
                        raise ApiError(code if isinstance(code,str) else 'APPROVAL_UPSTREAM_ERROR',response.status_code)
                    return value
        except httpx.HTTPError as exc:
            raise TransportError(ambiguous=True) from exc
