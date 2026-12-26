import {useEffect,useState} from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

type Api=<T>(path:string)=>Promise<T>;
type Answer={api:Api;path:string;summary?:string|null;failed?:boolean};

export default function WorkAnswer({api,en,workId,round}:{api:Api;en:boolean;workId:string;round:number}){
  const path=`/work-items/${encodeURIComponent(workId)}/rounds/${round}/answer`;
  const [answer,setAnswer]=useState<Answer>();
  const [retry,setRetry]=useState(0);
  useEffect(()=>{
    let live=true;
    void api<{summary:string|null}>(path).then(({summary})=>{
      if(live)setAnswer({api,path,summary});
    }).catch(()=>{if(live)setAnswer({api,path,failed:true});});
    return ()=>{live=false;};
  },[api,path,retry]);

  if(answer?.api!==api||answer.path!==path)return <p role="status">{en?'Loading answer…':'正在读取回答…'}</p>;
  if(answer.failed)return <p role="alert">{en?'Could not load the verified answer.':'暂时无法读取经校验的回答。'} <button onClick={()=>{setAnswer(undefined);setRetry(x=>x+1);}}>{en?'Retry':'重试'}</button></p>;
  if(!answer.summary)return <p className="wb-muted">{en?'No text preview. Files are under Execution.':'此成果没有可预览的正文，可在执行详情中下载文件。'}</p>;
  return <div className="work-answer">
    <Markdown remarkPlugins={[remarkGfm]} skipHtml disallowedElements={['img','a']} unwrapDisallowed>{answer.summary}</Markdown>
  </div>;
}

export function PreviousAnswer(props:Parameters<typeof WorkAnswer>[0]){
  const [open,setOpen]=useState(false);
  return <details onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>{props.en?'View answer':'查看本轮回答'}</summary>
    {open&&<WorkAnswer {...props}/>}
  </details>;
}
