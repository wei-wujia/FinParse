"""Free-only native DashScope adapters; completely separate from chat ledgers."""
import json, os, re, sqlite3, threading, time
from datetime import date
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urlparse
import httpx
import numpy as np
from .common import ROOT, read, write, now, fingerprint

class RetrievalError(RuntimeError): pass
class PoolChanged(RetrievalError): pass
class QuotaExhausted(RetrievalError): pass
POOL_LOCK=threading.RLock()
ENDPOINTS={'embedding':'/api/v1/services/embeddings/text-embedding/text-embedding',
           'rerank':'/api/v1/services/rerank/text-rerank/text-rerank',
           'multimodal':'/api/v1/services/embeddings/multimodal-embedding/multimodal-embedding'}

class Client:
    def __init__(self, folder=None, config=None, sender=None, sleeper=time.sleep):
        self.folder=Path(folder or ROOT/'retrieval');self.folder.mkdir(parents=True,exist_ok=True)
        self.config=config or read(ROOT/'config/retrieval.json');self.sender=sender;self.sleep=sleeper
        self.db=self.folder/'usage.sqlite'
        with self.connect() as con:
            con.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, pool TEXT, model TEXT, logical_id TEXT, attempt INTEGER, time TEXT, state TEXT, actual_tokens INTEGER, error TEXT, elapsed REAL, receipt TEXT)')
        self.pool_file=self.folder/'pools.json'
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db,timeout=30)
        try:
            with c:yield c
        finally:c.close()
    def state(self):
        return read(self.pool_file) if self.pool_file.exists() else {'embedding':0,'rerank':0,'disabled':{},'transitions':[]}
    def selected(self,pool):
        with POOL_LOCK:
            state=self.state();models=self.config[pool]
            while state[pool]<len(models):
                m=models[state[pool]]
                if date.fromisoformat(m['expires'])<date.today():
                    self.disable(pool,m['model'],'授权免费额度已到期');state=self.state();continue
                if not self.config.get('free_only') or not m.get('free_stop_confirmed'):
                    raise RetrievalError('仅免费额度保护配置缺失，停止真实请求')
                return m
            raise RetrievalError(pool+' 免费模型池不可用')
    def disable(self,pool,model,reason):
        with POOL_LOCK:
            s=self.state();m=self.config[pool][s[pool]]
            if m['model']!=model:return
            s['disabled'][model]={'reason':reason,'time':now()};s['transitions'].append({'pool':pool,'from':model,'reason':reason,'time':now()});s[pool]+=1;write(self.pool_file,s)
    def summary(self):
        with self.connect() as c:
            rows=c.execute('SELECT pool,model,state,count(*),sum(actual_tokens),sum(actual_tokens IS NULL) FROM requests GROUP BY pool,model,state').fetchall()
        return [{'pool':p,'model':m,'state':s,'requests':n,'actual_tokens':t,'usage_unknown':unknown>0,'unknown_usage_requests':unknown} for p,m,s,n,t,unknown in rows]
    def validation(self,logical_id,error=None):
        with self.connect() as c:
            row=c.execute('SELECT id,receipt FROM requests WHERE logical_id=? AND state="http_success" ORDER BY attempt DESC LIMIT 1',(logical_id,)).fetchone()
            if row:
                path=self.folder/row[1];v=read(path);v['validation']={'passed':error is None,'error':error,'time':now()};write(path,v)
                if error:c.execute('UPDATE requests SET state="validation_error",error=? WHERE id=?',(error,row[0]))
    def request(self,pool,model,body,logical_id):
        base=urlparse(self.config['base_url'])
        if base.scheme!='https' or not re.fullmatch(r'llm-[a-z0-9]+\.cn-beijing\.maas\.aliyuncs\.com',base.hostname or '') or base.path!='/compatible-mode/v1':
            raise RetrievalError('必须使用已授权北京业务空间官方地址')
        current=self.selected(pool)
        if current['model']!=model:raise PoolChanged('当前模型已切换；向量必须按新模型重建索引')
        key=os.environ.get('DASHSCOPE_API_KEY')
        endpoint='multimodal' if model=='tongyi-embedding-vision-flash' else pool
        url=f'https://{base.hostname}'+ENDPOINTS[endpoint]
        with self.connect() as c:
            prior=c.execute('SELECT attempt,state,receipt FROM requests WHERE logical_id=? ORDER BY attempt',(logical_id,)).fetchall()
        for _,state,receipt in prior:
            if state=='http_success':return read(self.folder/receipt)['response'],True
        if not key and self.sender is None:raise RetrievalError('服务端未配置 DASHSCOPE_API_KEY')
        if prior and prior[-1][1] in ('sending','uncertain'):
            raise RetrievalError('上次发送状态不确定；未自动重复消费，需核对记录后恢复')
        if prior and prior[-1][1] not in ('retryable',):raise RetrievalError('此前请求已失败：'+prior[-1][1])
        start_attempt=(prior[-1][0]+1) if prior else 1
        for attempt in range(start_attempt,3):
            request_id=fingerprint([logical_id,attempt]);receipt=f'receipts/{request_id}.json';started=time.perf_counter()
            write(self.folder/receipt,{'id':request_id,'logical_id':logical_id,'time':now(),'url':url,'body':body,'state':'sending'})
            with self.connect() as c:
                c.execute('INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?)',(request_id,pool,model,logical_id,attempt,now(),'sending',None,None,0,receipt))
            state='failed';tokens=None;error=None;data=None;code_status=None
            try:
                if self.sender:
                    code_status,data=self.sender(url,body)
                else:
                    with httpx.Client(timeout=self.config.get('timeout_seconds',120),trust_env=False) as h:
                        response=h.post(url,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},json=body)
                    code_status=response.status_code
                    try:data=response.json()
                    except ValueError:data={'unparsed_body':response.text[:50000]}
                # Persist the actual response BEFORE decoding business fields.
                usage=data.get('usage',{}) if isinstance(data,dict) else {}
                raw_tokens=usage.get('total_tokens')
                if isinstance(raw_tokens,int) and not isinstance(raw_tokens,bool) and raw_tokens>=0:tokens=raw_tokens
                code=data.get('code') if isinstance(data,dict) else None
                if not code and isinstance(data,dict) and isinstance(data.get('error'),dict):code=data['error'].get('code')
                if code=='AllocationQuota.FreeTierOnly':
                    state='quota_exhausted';error=code
                elif code_status==429 or code_status in (500,502,503,504):
                    state='retryable';error=str(code or code_status)
                elif not 200<=code_status<300 or not isinstance(data,dict) or 'unparsed_body' in data or code:
                    state='invalid_response' if 200<=code_status<300 else 'http_error';error=str(code or code_status)
                else:state='http_success'
            except (httpx.TimeoutException,httpx.TransportError) as ex:
                # This logical request may be charged. Record uncertainty even if
                # the permitted second send succeeds; never reset usage history.
                state='retryable' if attempt==1 else 'uncertain';error=type(ex).__name__
            except Exception as ex:
                state='failed';error=type(ex).__name__
            elapsed=time.perf_counter()-started
            write(self.folder/receipt,{'id':request_id,'logical_id':logical_id,'time':now(),'url':url,'body':body,'http_status':code_status,'response':data,'state':state,'error':error,'actual_tokens':tokens,'elapsed':elapsed,'possibly_charged':data is None})
            with self.connect() as c:c.execute('UPDATE requests SET state=?,actual_tokens=?,error=?,elapsed=? WHERE id=?',(state,tokens,error,elapsed,request_id))
            if state=='http_success':return data,False
            if state=='quota_exhausted':
                self.disable(pool,model,'官方 AllocationQuota.FreeTierOnly');raise QuotaExhausted(model+' 免费额度耗尽')
            if state=='retryable' and attempt<2:self.sleep(min(attempt*2,4));continue
            raise RetrievalError(f'{pool} 请求失败：{state} / {error}')
        raise RetrievalError('有限重试已用完；未追加发送')
    def embeddings(self,texts,model,dimension,role='document',source_key=''):
        if not texts or len(texts)>20 or role not in ('document','query'):raise ValueError('向量输入不符')
        if model=='tongyi-embedding-vision-flash':
            body={'model':model,'input':{'contents':[{'text':t} for t in texts]}}
        else:body={'model':model,'input':{'texts':texts},'parameters':{'dimension':dimension,'text_type':role,'output_type':'dense'}}
        logical=fingerprint(['embedding',model,dimension,role,source_key,body]);data,cached=self.request('embedding',model,body,logical)
        rows=data.get('output',{}).get('embeddings',[])
        try:
            if len(rows)!=len(texts):raise ValueError('数量不符')
            by_index={int(row.get('text_index',row.get('index',-1))):row['embedding'] for row in rows}
            if set(by_index)!=set(range(len(texts))):raise ValueError('序号不符')
            arr=np.asarray([by_index[i] for i in range(len(texts))],dtype=np.float32)
            if arr.shape!=(len(texts),dimension) or not np.isfinite(arr).all() or (np.linalg.norm(arr,axis=1)==0).any():raise ValueError('维度或向量非法')
        except (ValueError,KeyError,TypeError) as ex:
            self.validation(logical,'向量响应格式错误：'+str(ex));raise RetrievalError('向量响应格式错误：'+str(ex))
        self.validation(logical)
        return arr,data.get('usage',{}),cached
    def rerank(self,query,texts):
        while True:
            m=self.selected('rerank')['model'];body={'model':m,'input':{'query':query,'documents':texts},'parameters':{'top_n':len(texts)}}
            try:data,cached=self.request('rerank',m,body,fingerprint(['rerank',body]));break
            except QuotaExhausted:continue
        try:
            rows=data['output']['results'];indices=[r['index'] for r in rows]
            if sorted(indices)!=list(range(len(texts))):raise ValueError('排序序号缺失或重复')
            if any(not isinstance(r['relevance_score'],(int,float)) or not np.isfinite(r['relevance_score']) or not 0<=r['relevance_score']<=1 for r in rows):raise ValueError('排序分数非法')
        except (ValueError,KeyError,TypeError) as ex:
            self.validation(fingerprint(['rerank',body]),'排序响应格式错误：'+str(ex));raise RetrievalError('排序响应格式错误：'+str(ex))
        self.validation(fingerprint(['rerank',body]))
        return rows,m,data.get('usage',{}),cached
