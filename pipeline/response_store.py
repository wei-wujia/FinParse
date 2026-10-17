"""Append-only response reuse and send guards, independent of code/UI versions.

Only a confirmed original HTTP receipt can be reused. Original ledgers, bodies,
receipts and uncertain reservations are never rewritten by this module.
"""
import copy
import json
import sqlite3
import threading
import uuid
from contextlib import closing,contextmanager
from contextvars import ContextVar
from pathlib import Path
from .common import read, write, sha, fingerprint, now
from .release_io import exclusive

_lock=threading.RLock()
_imported=set()
_indices={}
_budget=ContextVar('model_request_budget',default=None)

@contextmanager
def request_budget(baseline_ids,maximum_new_requests):
    if type(maximum_new_requests) is not int or maximum_new_requests<1:raise ValueError('请求上限非法')
    token=_budget.set((frozenset(baseline_ids),maximum_new_requests))
    try:yield
    finally:_budget.reset(token)

class ReceiptBlocked(PermissionError):pass

def logical_key(messages, response_format):
    return fingerprint({'messages':messages,'response_format':response_format})

def safe(root,relative):
    relative=Path(relative)
    if relative.is_absolute() or '..' in relative.parts:raise ValueError('响应来源路径非法')
    path=(root/relative).resolve()
    if not path.is_relative_to(root.resolve()):raise ValueError('响应来源超出当前版本')
    return path

def rows(root):
    file=root/'runs/free_token_ledger.sqlite'
    if not file.is_file():return {}
    with closing(sqlite3.connect(file.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        return {x[0]:dict(zip(('id','time','model','reserved','actual','state'),x))
                for x in db.execute('select id,time,model,reserved_tokens,actual_tokens,state from requests')}

def source_sha(root,body):
    """Historical prompts name the immutable announcement; no review labels."""
    aid=None
    for message in body.get('messages',[]):
        if message.get('role')!='user':continue
        try:data=json.loads(message.get('content',''))
        except (ValueError,TypeError):continue
        if not isinstance(data,dict):continue
        for candidate in (data,data.get('metadata',{}),data.get('document',{})):
            if isinstance(candidate,dict) and candidate.get('announcement_id'):
                aid=candidate['announcement_id'];break
        if aid:break
    if not aid:return None
    for name in ('manifest.json','multitype_manifest.json','uploads_manifest.json'):
        file=root/'data'/name
        if file.is_file():
            match=next((x for x in read(file) if x['announcement_id']==aid),None)
            if match:return match['sha256'].lower()
    return None

def _record(root,rid,row=None):
    row=row or rows(root).get(rid)
    if not row:return None
    folder=root/'runs/http_transport'/rid;meta_file=folder/'request_metadata.json'
    if not meta_file.is_file():return None
    meta=read(meta_file)
    if meta.get('request_id')!=rid or meta.get('model')!=row['model']:return None
    record={'request_id':rid,'model':row['model'],'state':row['state'],
            'retry_session_id':meta.get('retry_session_id'),
            'logical_key':meta.get('input_sha256'),'source_sha256':meta.get('source_sha256'),
            'metadata_path':meta_file.relative_to(root).as_posix(),'metadata_sha256':sha(meta_file)}
    capabilities=folder/'capabilities.json';response=folder/'response.json'
    if capabilities.is_file():
        cap=read(capabilities);plan=safe(root,cap['actual_body_path'])
        body=read(plan)['body']
        if fingerprint(body)!=cap['actual_body_sha256']:raise ValueError('原发送计划哈希不一致')
        record.update(body_sha256=cap['actual_body_sha256'],schema_sha256=cap.get('full_schema_sha256'),
                      source_sha256=record['source_sha256'] or source_sha(root,body),
                      plan_path=cap['actual_body_path'],plan_sha256=sha(plan),
                      capabilities_path=capabilities.relative_to(root).as_posix(),capabilities_sha256=sha(capabilities))
    if response.is_file():
        record.update(response_path=response.relative_to(root).as_posix(),response_sha256=sha(response))
    if record['logical_key']:
        path=root/'runs/response_reuse/records'/(rid+'.json')
        # A concurrent history scan may see an in-flight reservation. Preserve
        # that observation, then append completion facts rather than replacing
        # it or permanently treating a later confirmed receipt as uncertain.
        if path.exists() and read(path)!=record:
            path=path.with_name(rid+'-'+fingerprint(record)+'.json')
        if not path.exists():write(path,record)
        return read(path)
    return None

def import_history(root):
    root=Path(root);out={'imported':0,'guarded':0,'errors':[]}
    with _lock:
        for rid,row in rows(root).items():
            file=root/'runs/response_reuse/records'/(rid+'.json')
            if file.exists() and read(file).get('state')==row['state']:continue
            try:
                record=_record(root,rid,row)
                if record:
                    out['imported']+=1
                    out['guarded']+=int(record['state']!='completed')
            except Exception as exc:
                out['errors'].append({'request_id':rid,'error':str(exc)})
                meta_file=root/'runs/http_transport'/rid/'request_metadata.json'
                try:
                    meta=read(meta_file);key=meta['input_sha256']
                    target=root/'runs/response_reuse/legacy_guards'/('corrupt-'+rid+'.json')
                    if not target.exists():write(target,{'logical_key':key,'source_path':meta_file.relative_to(root).as_posix(),
                        'source_sha256':sha(meta_file),'reason':'原发送来源损坏，不能确认复用，禁止退回新增请求','automatic_retry_allowed':False})
                except (OSError,ValueError,KeyError,TypeError):pass
        # Legacy cache attempts with no confirmed receipt remain guards even
        # if their process died before recording a request ID.
        for namespace in ('live_atomic_v1425','release_pledge'):
            base=root/'cache'/namespace
            for attempt in base.glob('**/attempt.json'):
                if (attempt.parent/'received.json').exists():continue
                request=attempt.parent/'request.json'
                if not request.is_file():continue
                data=read(request)
                if 'messages' not in data or 'response_format' not in data:continue
                key=logical_key(data['messages'],data['response_format'])
                target=root/'runs/response_reuse/legacy_guards'/(fingerprint(attempt.relative_to(root).as_posix())+'.json')
                if not target.exists():write(target,{'logical_key':key,'source_path':attempt.relative_to(root).as_posix(),
                    'source_sha256':sha(attempt),'automatic_retry_allowed':False})
        _imported.add(str(root.resolve()))
    return out

def _ensure(root):
    if str(root.resolve()) not in _imported:import_history(root)

def records(root,key):
    _ensure(root)
    # Small immutable index; selected records are checked against their actual
    # source files before use. There is no cache key containing code hashes.
    folder=root/'runs/response_reuse/records'
    stamp=folder.stat().st_mtime_ns if folder.exists() else 0
    with _lock:
        prior=_indices.get(str(root))
        if not prior or prior[0]!=stamp:
            index={}
            for path in folder.glob('*.json'):
                record=read(path);index.setdefault(record['logical_key'],[]).append(record)
            _indices[str(root)]=(stamp,index)
        return _indices[str(root)][1].get(key,[])

def decode(root,record,client):
    current=rows(root).get(record['request_id'])
    if not current or current['state']!='completed' or type(current['actual']) is not int or current['actual']<=0:
        raise ReceiptBlocked('原收件账本未确认完成，不能作为可复用响应')
    for field in ('metadata','response','capabilities','plan'):
        path=safe(root,record[field+'_path'])
        if sha(path)!=record[field+'_sha256']:raise ReceiptBlocked('原始响应来源变化，拒绝复用：'+field)
    meta=read(safe(root,record['metadata_path']));cap=read(safe(root,record['capabilities_path']))
    if meta['input_sha256']!=record['logical_key'] or meta['model']!=client.model:
        raise ReceiptBlocked('原发送元数据与响应索引不一致')
    receipt=read(safe(root,record['response_path']))
    data=json.loads(receipt['body'])
    if receipt.get('status_code')!=200 or data.get('model')!=client.model:raise ReceiptBlocked('原响应模型或HTTP状态不符')
    choice=data['choices'][0];message=choice['message'];usage=data.get('usage',{})
    if choice.get('finish_reason')!='stop' or message.get('refusal') or not isinstance(message.get('content'),str):
        raise ReceiptBlocked('原响应不完整，不作为成功收件复用')
    if type(usage.get('total_tokens')) is not int or usage['total_tokens']!=current['actual']:
        raise ReceiptBlocked('原响应实际用量与账本不符')
    return {'text':message['content'],'usage':usage,'model':client.model,'request_id':record['request_id'],
            'reserved_tokens':current['reserved'],'transport_seconds':0,'response_reused':True,
            'new_api_calls':0,'original_response_sha256':record['response_sha256'],
            'original_response_path':record['response_path'],**cap}

def lookup(client,messages,fmt):
    root=client.root;key=logical_key(messages,fmt);body=client.build_body(messages,fmt)
    schema=fingerprint((fmt.get('json_schema') or {}).get('schema'))
    binding=client.config.get('receipt_source_sha256')
    for record in records(root,key):
        if record['model']!=client.model or record['state']!='completed':continue
        if record.get('body_sha256')!=fingerprint(body) or record.get('schema_sha256')!=schema:continue
        if binding and record.get('source_sha256')!=binding.lower():continue
        return decode(root,record,client)
    return None

def assert_no_unknown(root,key,session=None):
    ledger=rows(root)
    for record in records(root,key):
        state=ledger.get(record['request_id'],{}).get('state',record['state'])
        retryable=state in ('http_429','http_500','http_502','http_503','http_504')
        allowed_retry=retryable and session is not None and record.get('retry_session_id')==session
        if state not in ('completed','connection_not_established','free_exhausted') and not allowed_retry:
            raise ReceiptBlocked('同一实际请求已有未确认发送；跨版本保留预留，禁止自动重发：'+record['request_id'])
    for path in (root/'runs/response_reuse/legacy_guards').glob('*.json'):
        record=read(path)
        if record['logical_key']==key:
            if sha(safe(root,record['source_path']))!=record['source_sha256']:raise ReceiptBlocked('历史发送保护来源变化')
            raise ReceiptBlocked('同一请求有历史失败或不确定发送记录；不能因换版或改界面重发')

def request(client,messages,fmt,send):
    root=client.root;key=logical_key(messages,fmt)
    identity=fingerprint({'logical':key,'model':client.model,'endpoint':client.pool['base_url'],
                          'body':fingerprint(client.build_body(messages,fmt))})
    folder=root/'runs/response_reuse/dispatch'/identity
    client.last_request_id=None
    with exclusive(folder):
        found=lookup(client,messages,fmt)
        if found:return found
        session=getattr(client,'retry_session_id',None)
        assert_no_unknown(root,key,session)
        for path in folder.glob('attempt-*.json'):
            outcome=path.with_name(path.stem.replace('attempt-','outcome-')+'.json')
            if not outcome.exists():raise ReceiptBlocked('已有发送意向未结束；禁止重发')
            record=read(outcome)
            if record.get('retry_session_id')!=session or record.get('safe_retry') is not True:
                raise ReceiptBlocked('历史失败发送不自动重新开始；保留原记录')
        if getattr(client,'allow_new_requests',True) is not True:raise ReceiptBlocked('本轮新增请求上限已到；已有收件仍可复用')
        budget=_budget.get()
        if budget and len(set(rows(root))-budget[0])>=budget[1]:raise ReceiptBlocked('固定观察批次请求上限已到；不扩大批次')
        token=uuid.uuid4().hex
        write(folder/('attempt-'+token+'.json'),{'time':now(),'logical_key':key,'model':client.model,'retry_session_id':session})
        try:
            result=send()
        except Exception as exc:
            rid=getattr(client,'last_request_id',None)
            if rid:_record(root,rid)
            safe_retry=getattr(exc,'retryable',False) is True or getattr(exc,'status_code',None) in (429,500,502,503,504)
            write(folder/('outcome-'+token+'.json'),{'time':now(),'request_id':rid,'retry_session_id':session,
                  'safe_retry':safe_retry,'error':type(exc).__name__})
            raise
        write(folder/('outcome-'+token+'.json'),{'time':now(),'request_id':result['request_id'],
              'retry_session_id':session,'safe_retry':False,'state':'received'})
        return result

def store_confirmed(client,result):
    _record(client.root,result['request_id'])
