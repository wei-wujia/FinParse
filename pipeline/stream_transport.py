"""Durable OpenAI-compatible SSE receipt, independent of extraction/schema."""
import json,time
import httpx

def receive(client,url,encoded,headers,folder,key,max_seconds=300):
    start=time.monotonic();content=[];reasoning=[];usage=None;model=None;finish=None;refusal=None;size=0
    rawpath=folder/'stream-received.ndjson';folder.mkdir(parents=True,exist_ok=True)
    with client.stream('POST',url,content=encoded,headers=headers) as response:
        from .common import write,now
        write(folder/'stream-headers.json',{'time':now(),'status_code':response.status_code,'content_type':response.headers.get('content-type'),'stream_requested':True})
        if response.status_code>=400 or 'application/json' in response.headers.get('content-type',''):
            response.read();return response
        with rawpath.open('x',encoding='utf-8') as log:
            for line in response.iter_lines():
                if time.monotonic()-start>max_seconds:raise httpx.ReadTimeout('流式接收超过单次总时限；保留已收片段及不确定预留')
                if not line or line.startswith(':'):continue
                if not line.startswith('data:'):continue
                value=line[5:].strip()
                if value=='[DONE]':break
                size+=len(value.encode('utf-8'))
                if size>16*1024*1024:raise httpx.RemoteProtocolError('流式响应超出接收上限')
                log.write(value.replace(key,'[REDACTED_API_KEY]')+'\n');log.flush()
                try:chunk=json.loads(value)
                except ValueError:raise httpx.RemoteProtocolError('流式数据不是有效JSON') from None
                if chunk.get('error'):raise httpx.RemoteProtocolError('流式服务返回错误；已保存原响应')
                actual=chunk.get('model')
                if actual:
                    if model and actual!=model:raise httpx.RemoteProtocolError('流式响应模型发生变化')
                    model=actual
                if chunk.get('usage') is not None:usage=chunk['usage']
                for choice in chunk.get('choices',[]):
                    if choice.get('index',0)!=0:continue
                    delta=choice.get('delta') or {}
                    if delta.get('content'):content.append(delta['content'])
                    if delta.get('reasoning_content'):reasoning.append(delta['reasoning_content'])
                    if delta.get('refusal'):refusal=delta['refusal']
                    if choice.get('finish_reason') is not None:finish=choice['finish_reason']
    # Missing usage/stop are intentionally passed to the unchanged strict
    # provider checks; partial chunks never become a successful extraction.
    payload={'model':model,'usage':usage,'choices':[{'index':0,'finish_reason':finish,'message':{'content':''.join(content),'reasoning_content':''.join(reasoning),'refusal':refusal}}]}
    return httpx.Response(200,json=payload)
