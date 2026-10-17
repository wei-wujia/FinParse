"""Explicit free-model allowlist, per-model exhaustion and auditable fallback."""
import copy,json,os,re,sqlite3,time,uuid
from contextlib import closing
from datetime import datetime,timedelta,timezone,date
from pathlib import Path
from urllib.parse import urlparse
import httpx
from .common import ROOT,CONFIG,read,write,now,fingerprint
from .provider import BailianClient,ModelApiError,FreeTierExhausted,error_code

VERSION='v1414-free-pool-1'

def exhausted(response):
    if response.status_code!=403:return False
    code=error_code(response)
    if code=='AllocationQuota.FreeTierOnly':return True
    try:message=(response.json().get('error') or {}).get('message','')
    except (ValueError,AttributeError):return False
    return code=='insufficient_quota' and 'Free quota exhausted' in message

class FreeModelClient(BailianClient):
    def __init__(self,entry,pool,**kwargs):
        super().__init__(**kwargs);self.entry=entry;self.pool=pool;self.model=entry['model']
    def halt_path(self):return self.root/'runs/model_halts'/f'{fingerprint(self.model)[:24]}.json'
    def is_halted(self):
        old=self.root/'runs/free_tier_halt.json'
        return self.halt_path().exists() or old.exists() and read(old).get('model')==self.model
    def preflight(self):
        reasons=[];entry=self.entry;url=self.pool.get('base_url','');u=urlparse(url)
        if not self.config.get('enabled') or self.config.get('mode')!='live':reasons.append('真实调用未开启')
        if not self.config.get('free_only') or entry.get('free_stop_enabled') is not True:reasons.append('此模型未确认免费额度用完即停')
        if not re.fullmatch(r'[A-Za-z0-9_.:-]+',self.model or ''):reasons.append('模型标识缺失或无效')
        if self.model not in [m['model'] for m in self.pool.get('models',[])]:reasons.append('模型未列入用户指定顺序')
        if u.scheme!='https' or not re.fullmatch(r'[A-Za-z0-9-]+\.cn-beijing\.maas\.aliyuncs\.com',u.hostname or '') or u.path.rstrip('/')!='/compatible-mode/v1' or u.port or u.username or u.password or u.query or u.fragment:reasons.append('地址不是已确认的北京业务空间格式')
        if url!=self.pool.get('approved_base_url'):reasons.append('地址与用户确认不符')
        if not self.environ.get(self.config['api_key_env']):reasons.append('未配置API Key')
        try:
            expiry=date.fromisoformat(entry.get('expiry',''))
            if expiry<datetime.now(timezone(timedelta(hours=8))).date():reasons.append('此模型免费额度已过期')
        except (ValueError,TypeError):reasons.append('缺少此模型免费额度到期日')
        if self.is_halted():reasons.append('此模型免费额度已耗尽，按模型单独锁定')
        return {'ready':not reasons,'reasons':reasons,'model':self.model,'free_only':True,'reported_remaining_tokens':entry.get('remaining_tokens'),
            'balance_is_live':False,'local_reservation_limit_enforced':False,'key_present':bool(self.environ.get(self.config['api_key_env']))}
    def build_body(self,messages,response_format):
        return {'model':self.model,'messages':messages,'response_format':response_format,'max_tokens':self.config['max_output_tokens'],'temperature':0,'enable_thinking':False,'stream':False}
    def reserve(self,tokens):
        db=self.root/'runs/free_token_ledger.sqlite';db.parent.mkdir(parents=True,exist_ok=True);request_id=uuid.uuid4().hex
        with closing(sqlite3.connect(db)) as con:
            with con:
                con.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY,time TEXT,model TEXT,reserved_tokens INTEGER,actual_tokens INTEGER,state TEXT)')
                con.execute('INSERT INTO requests VALUES (?,?,?,?,?,?)',(request_id,now(),self.model,tokens,None,'uncertain'))
        return request_id
    def request(self,messages,response_format,batch=False):
        gate=self.preflight()
        if not gate['ready']:raise PermissionError('；'.join(gate['reasons']))
        c=self.config;encoded=json.dumps(self.build_body(messages,response_format),ensure_ascii=False).encode('utf-8')
        if len(encoded)>c['max_input_tokens']:raise ValueError('请求超预算，不静默截断')
        reserve=len(encoded)+c['max_output_tokens'];rid=self.reserve(reserve);self.last_request_id=rid;folder=self.root/'runs/http_transport'/rid;start=time.monotonic()
        write(folder/'request_metadata.json',{'time':now(),'model':self.model,'request_id':rid,'request_bytes':len(encoded),'input_sha256':fingerprint({'messages':messages,'response_format':response_format}),'mode':'free_only','source_sha256':c.get('receipt_source_sha256'),'retry_session_id':getattr(self,'retry_session_id',None)})
        try:
            with httpx.Client(timeout=c['timeout_seconds'],transport=self.transport,follow_redirects=False,trust_env=c.get('http_trust_env',True)) as client:
                headers={'Authorization':'Bearer '+self.environ[c['api_key_env']],'Content-Type':'application/json'}
                url=self.pool['base_url'].rstrip('/')+'/chat/completions'
                if self.entry.get('stream') is True:
                    from .stream_transport import receive
                    r=receive(client,url,encoded,headers,folder,self.environ[c['api_key_env']],self.entry.get('max_stream_seconds',300))
                else:r=client.post(url,content=encoded,headers=headers)
        except (httpx.TimeoutException,httpx.NetworkError,httpx.RemoteProtocolError,httpx.DecodingError) as exc:
            key=self.environ[c['api_key_env']];message=str(exc).replace(key,'[REDACTED_API_KEY]')
            safe_retry=isinstance(exc,(httpx.ConnectTimeout,httpx.ConnectError,httpx.PoolTimeout))
            state='connection_not_established' if safe_retry else 'server_receipt_unknown'
            write(folder/'error.json',{'time':now(),'model':self.model,'request_id':rid,'error':message,'error_type':type(exc).__name__,'trust_env':c.get('http_trust_env',True),'state':state,'reservation_retained':True,'automatic_retry_allowed':safe_retry})
            if safe_retry:self._finish(rid,None,'connection_not_established')
            raise ModelApiError('模型连接失败或超时；保留账本预留',request_id=rid,send_state=state,retryable=safe_retry) from None
        key=self.environ[c['api_key_env']];safe=r.text.replace(key,'[REDACTED_API_KEY]')
        write(folder/'response.json',{'time':now(),'model':self.model,'status_code':r.status_code,'request_id':rid,'body':safe})
        if exhausted(r):
            write(self.halt_path(),{'time':now(),'model':self.model,'code':error_code(r),'request_id':rid,'source':'官方HTTP免费额度耗尽'})
            self._finish(rid,None,'free_exhausted');raise FreeTierExhausted('此模型免费额度耗尽',403,error_code(r))
        if r.status_code>=400:
            self._finish(rid,None,f'http_{r.status_code}');raise ModelApiError(f'HTTP {r.status_code} {error_code(r)}',r.status_code,error_code(r))
        try:data=r.json()
        except ValueError:raise ModelApiError('HTTP响应不是JSON') from None
        usage=data.get('usage');trusted=isinstance(usage,dict) and type(usage.get('total_tokens')) is int and usage['total_tokens']>0
        # Charge known usage even for a truncated/refused output; keep it a failed extraction.
        if trusted:self._finish(rid,usage,'response_received')
        if data.get('model')!=self.model:raise ModelApiError('响应模型与所请求标识不一致')
        try:choice=data['choices'][0];message=choice['message']
        except (KeyError,IndexError,TypeError):raise ModelApiError('HTTP成功但缺少模型响应') from None
        if choice.get('finish_reason')!='stop' or message.get('refusal'):raise ModelApiError('模型拒答或响应被截断')
        if not trusted:raise ModelApiError('没有可信usage，保留不确定预留')
        if not isinstance(message.get('content'),str):raise ModelApiError('缺少文本输出')
        self._finish(rid,usage,'completed')
        return {'text':message['content'],'usage':usage,'model':self.model,'request_id':rid,'reserved_tokens':reserve,'transport_seconds':round(time.monotonic()-start,3),'provider_version':VERSION}

class PoolUnavailable(PermissionError):pass

class FreeModelRouter:
    def __init__(self,pool,config,root=ROOT,environ=None,transport=None,event=lambda x:None,max_calls=15):
        self.pool=pool;self.config=config;self.root=Path(root);self.environ=environ if environ is not None else os.environ
        self.transport=transport;self.event=event;self.max_calls=max_calls;self.calls=0
    def call(self,messages,response_format):
        if not self.pool.get('automatic_free_fallback'):raise PoolUnavailable('未启用用户授权的免费模型切换')
        seen=set()
        for entry in self.pool.get('models',[]):
            if entry['model'] in seen:raise ValueError('模型顺序含重复标识')
            seen.add(entry['model']);client=FreeModelClient(entry,self.pool,config=copy.deepcopy(self.config),root=self.root,environ=self.environ,transport=self.transport)
            if client.is_halted():self.event({'time':now(),'action':'skip_exhausted','model':entry['model']});continue
            gate=client.preflight()
            if not gate['ready']:raise PoolUnavailable('；'.join(gate['reasons']))
            for attempt in range(1,4):
                if self.calls>=self.max_calls:raise PoolUnavailable('本轮调用次数上限，未扩大批次')
                self.calls+=1;self.event({'time':now(),'action':'request_start','model':entry['model'],'attempt':attempt,'calls':self.calls})
                try:
                    output=client.request(messages,response_format,batch=True)
                    self.event({'time':now(),'action':'response_received','model':entry['model'],'request_id':output['request_id']});return output
                except FreeTierExhausted:
                    self.event({'time':now(),'action':'switch_after_exhaustion','model':entry['model'],'next_model':self.pool['models'][len(seen)]['model'] if len(seen)<len(self.pool['models']) else None});break
                except ModelApiError as exc:
                    transient=exc.status_code in (429,500,502,503,504) or (exc.retryable is True and exc.send_state=='connection_not_established')
                    self.event({'time':now(),'action':'request_failed','model':entry['model'],'attempt':attempt,'retryable':transient,'error':str(exc)})
                    if transient and attempt<3:time.sleep(attempt*2);continue
                    raise
        raise PoolUnavailable('已确认模型均耗尽，或尚未提供下一模型完整标识与免费保护配置')
