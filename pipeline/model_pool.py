"""Versioned free-only transport capabilities. Old pool and ledger stay intact."""
import copy,json,time,uuid
from .common import ROOT,read,write,now,fingerprint
from .free_model_pool import FreeModelClient,FreeModelRouter,PoolUnavailable
from .provider import ModelApiError,FreeTierExhausted

VERSION='v1425-provider-capabilities-1'
POOL_PATH=ROOT/'config/免费模型顺序_v1425.json'

def record_body_plan(path,body,metadata):
    """Shared immutable send plan for standard and compatibility transports."""
    if path.exists():
        if fingerprint(read(path)['body'])!=fingerprint(body):raise ValueError('已存发送计划与内容指纹不符')
    else:write(path,{'time':now(),'body':body,'metadata':metadata,'contains_api_key':False})

class CapabilityClient(FreeModelClient):
    def build_body(self,messages,response_format):
        body=super().build_body(copy.deepcopy(messages),copy.deepcopy(response_format))
        if 'enable_thinking' in self.entry:
            if type(self.entry['enable_thinking']) is not bool:raise ValueError('模型思考开关必须为布尔值')
            body['enable_thinking']=self.entry['enable_thinking']
        if self.entry.get('stream') is True:
            body['stream']=True;body['stream_options']={'include_usage':True}
        if 'thinking_budget' in self.entry:
            budget=self.entry['thinking_budget']
            if type(budget) is not int or not 1<=budget<=32768:raise ValueError('思考长度设置不合法')
            body['thinking_budget']=budget
        mode=self.entry.get('output_mode','json_schema')
        if mode=='json_object':
            if response_format.get('type')!='json_schema':
                raise ValueError('本流程必须提供本地严格Schema，不能省略字段约束')
            schema=response_format['json_schema']['schema']
            body['response_format']={'type':'json_object'}
            body['messages'].append({'role':'user','content':'返回单个JSON对象，不输出Markdown。下列JSON Schema在本地严格校验；必须逐项符合，额外字段、错误空值原因、无效原文引用均会拒绝。\n'+json.dumps(schema,ensure_ascii=False,separators=(',',':'))})
        elif mode!='json_schema':raise ValueError('未登记输出能力，禁止自动降级')
        from .wire_schema import apply
        return apply(body,response_format)

    def request(self,messages,response_format,batch=False):
        from .response_store import lookup,request,store_confirmed
        existing=lookup(self,messages,response_format)
        if existing:return existing
        gate=self.preflight()
        if not gate['ready']:raise PermissionError('；'.join(gate['reasons']))
        body=self.build_body(messages,response_format);key=fingerprint(body)
        path=self.root/'runs/transport_plans'/f'{key}.json'
        full=response_format.get('json_schema',{}).get('schema');wire=body['response_format'].get('json_schema',{}).get('schema')
        changed=wire is not None and wire!=full
        metadata={'provider_version':'wire-schema-explicit-1','transport_response_format':body['response_format']['type'],
             'schema_enforcement':'server_subset_and_local_strict' if changed else ('local_strict' if wire is None else 'server_and_local'),
             'full_schema_sha256':fingerprint(full),'wire_schema_sha256':fingerprint(wire),
             'local_schema_relaxed':False,'thinking_enabled':body.get('enable_thinking'),'streaming_enabled':body.get('stream',False),
             'actual_body_sha256':key,'actual_body_path':path.relative_to(self.root).as_posix()}
        # Body plans are immutable receipts too. Identical requests may reuse the
        # plan, but must never replace its original timestamp or metadata.
        record_body_plan(path,body,metadata)
        response=request(self,messages,response_format,lambda:super(CapabilityClient,self).request(messages,response_format,batch))
        if response.get('response_reused'):return response
        response.update(metadata)
        write(self.root/'runs/http_transport'/response['request_id']/'capabilities.json',metadata)
        store_confirmed(self,response)
        return response

class CapabilityRouter(FreeModelRouter):
    def call(self,messages,response_format):
        if not self.pool.get('automatic_free_fallback'):raise PoolUnavailable('未启用用户授权的免费模型切换')
        from .response_store import lookup,assert_no_unknown,logical_key
        # Reading a confirmed receipt is allowed even after its model expires.
        # It does not change the authorized order for any new request.
        for entry in self.pool.get('models',[]):
            cached=CapabilityClient(entry,self.pool,config=copy.deepcopy(self.config),root=self.root,environ=self.environ,transport=self.transport)
            found=lookup(cached,messages,response_format)
            if found:
                self.event({'time':now(),'action':'reuse_confirmed_response','request_id':found['request_id'],'new_API_calls':0})
                return found
        if getattr(self,'confirmed_only',False):
            from .response_store import ReceiptBlocked
            raise ReceiptBlocked('已有收件无法核实；只读复用禁止转为新增请求')
        assert_no_unknown(self.root,logical_key(messages,response_format))
        retry_session=uuid.uuid4().hex
        seen=set()
        for index,entry in enumerate(self.pool.get('models',[])):
            if entry['model'] in seen:raise ValueError('模型顺序含重复标识')
            seen.add(entry['model'])
            client=CapabilityClient(entry,self.pool,config=copy.deepcopy(self.config),root=self.root,environ=self.environ,transport=self.transport)
            client.retry_session_id=retry_session
            if client.is_halted():self.event({'time':now(),'action':'skip_exhausted','model':entry['model']});continue
            gate=client.preflight()
            if gate['reasons']==['此模型免费额度已过期']:
                self.event({'time':now(),'action':'skip_expired','model':entry['model'],'expiry':entry['expiry']});continue
            if not gate['ready']:raise PoolUnavailable('；'.join(gate['reasons']))
            for attempt in range(1,4):
                if self.calls>=self.max_calls:raise PoolUnavailable('本轮调用次数上限，未扩大批次')
                client.allow_new_requests=self.calls<self.max_calls
                self.event({'time':now(),'action':'request_start','model':entry['model'],'attempt':attempt,'calls':self.calls,'output_mode':entry.get('output_mode','json_schema')})
                try:
                    output=client.request(messages,response_format,batch=True)
                    if not output.get('response_reused'):self.calls+=1
                    self.event({'time':now(),'action':'response_received','model':entry['model'],'request_id':output['request_id'],'schema_enforcement':output['schema_enforcement']})
                    return output
                except FreeTierExhausted:
                    self.calls+=1
                    self.event({'time':now(),'action':'switch_after_exhaustion','model':entry['model'],'next_model':self.pool['models'][index+1]['model'] if index+1<len(self.pool['models']) else None});break
                except ModelApiError as exc:
                    self.calls+=1
                    transient=exc.retryable if exc.retryable is not None else exc.status_code in (429,500,502,503,504)
                    self.event({'time':now(),'action':'request_failed','model':entry['model'],'attempt':attempt,'retryable':transient,'error':str(exc)})
                    if transient and attempt<3:time.sleep(attempt*2);continue
                    raise
        raise PoolUnavailable('已确认模型均耗尽；不切换未授权模型或付费模式')
