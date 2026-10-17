"""Authorized, source-backed local corrections. Never performs inference or OCR."""
import copy
import json
import math
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from .common import ROOT, VERSION, read, write, sha, now, fingerprint
from . import access_control as ac

LOCK = threading.RLock()
CODE = {
    'invalid_field_association': '原文证据与对应交易行不一致',
    'invalid_reference': '引用的原文位置不存在',
    'page_mismatch': '引用页码与原文位置不一致',
    'invalid_or_cross_block_quote': '引用文字与原文区块不一致',
    'value_not_supported': '字段值缺少原文直接支持',
    'missing_null_reason': '空值未说明原因',
    'unresolved_transaction_row': '无法唯一确定对应交易行',
    'duplicate_transaction_anchor': '多条事件指向同一交易行',
    'missing_transaction_rows': '原文交易行未完整覆盖',
}

@contextmanager
def database():
    path=ROOT/'data/result-repairs.sqlite'
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=30)
    db.row_factory=sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, actor TEXT, aid TEXT, body TEXT)')
    try:
        with db:yield db
    finally:db.close()

def store(value):
    with database() as db:
        db.execute('INSERT OR REPLACE INTO operations VALUES (?,?,?,?)',
                   (value['operation_id'],value['actor_id'],value['id'],json.dumps(value,ensure_ascii=False)))

def operation(user,oid):
    assert_session(user)
    if not isinstance(oid,str) or not re.fullmatch('[a-f0-9]{32}',oid):raise ValueError('无效处理编号')
    with database() as db:row=db.execute('SELECT body FROM operations WHERE id=?',(oid,)).fetchone()
    if not row:raise ac.AccessError('处理记录不存在',404)
    value=json.loads(row[0]);ac.authorize_doc(user,value['id'],write=True)
    if not ac.admin(user) and value['actor_id']!=user['id']:raise ac.AccessError('无权读取此处理操作')
    if value.get('new_run_id') and value['status']!='completed':
        path=ROOT/'runs'/value['new_run_id']/'run.json'
        if path.is_file():
            info=read(path)
            if info.get('repair_operation')==oid:
                value.update(status='completed',run_id=info['run_id'],result_status=info['status'],message='已恢复已保存的修正记录')
                store(value)
    # A process restart cannot silently resume a half-published correction.
    if value['status']=='running' and value['operation_id'] not in ACTIVE:
        value.update(status='interrupted',message='处理已中断，请重新发起；原结果保留')
        folder=ROOT/'runs'/value.get('new_run_id','-')
        if (folder/'run.json').is_file():
            info=read(folder/'run.json')
            if info.get('repair_operation')==oid:value.update(status='completed',run_id=info['run_id'],result_status=info['status'])
        store(value)
    return value

def latest(aid):
    rows=[]
    for p in (ROOT/'runs').glob('*/run.json'):
        r=read(p)
        if r.get('announcement_id')==aid and r.get('mode') not in ('ocr_llm','ocr_fault_fixture'):rows.append(r)
    return max(rows,key=lambda r:(r.get('started_at',''),r['run_id']))['run_id'] if rows else None

def source(user,aid,rid):
    assert_session(user)
    if not isinstance(aid,str) or not ac.is_upload(aid):raise ac.AccessError('仅支持上传公告的问题处理')
    ac.authorize_doc(user,aid,write=True)
    from .catalog import catalog
    if not any(d['announcement_id']==aid for d in catalog()):raise ValueError('公告已移出登记，不能新建修正')
    if not isinstance(rid,str) or not re.fullmatch(r'[A-Za-z0-9+_.-]+',rid):raise ValueError('无效来源运行')
    folder=ROOT/'runs'/rid
    if folder.is_symlink() or folder.resolve().parent!=(ROOT/'runs').resolve():raise ValueError('无效来源路径')
    info=read(folder/'run.json');ac.authorize_run(user,info)
    if info['announcement_id']!=aid or ac.run_scope(info)!='uploads':raise ac.AccessError('公告与运行不符')
    if info.get('status') not in ('completed','quality_failed','partial_failure'):raise ValueError('请选择已结束且有原文和结果的运行')
    if not all((folder/n).is_file() for n in ('result.json','parsed.json')):raise ValueError('尚无可修正的结果或原文，请先重试解析或重新处理公告')
    result=read(folder/'result.json');doc=read(folder/'parsed.json')
    from .release_guard import eligible
    meta,pdf=eligible(aid,include_deleted=False)
    if meta['doc_type']!=result['document'].get('doc_type') or meta['doc_type']!=info.get('doc_type'):raise ValueError('公告类型已改变，请先按新类型重新处理')
    if any(x['document']['announcement_id']!=aid for x in (result,doc)):raise ValueError('原文与结果公告不符')
    if len({sha(pdf),meta['sha256'],doc['source_sha256'],result['source_sha256']})!=1:raise ValueError('原文已变化，请重新处理公告')
    from .table_graph import local_only
    from .source_cache import session
    from .candidate_validation import prepared
    with session(),local_only():current=prepared(copy.deepcopy(doc),meta['doc_type'])
    signature=fingerprint({'files':{n:sha(folder/n) for n in ('run.json','result.json','parsed.json')},
                           'pdf':sha(pdf),'latest_run':latest(aid),'kind':meta['doc_type']})
    payload=copy.deepcopy(result['stages']['final']['payload'])
    return {'meta':meta,'info':info,'result':result,'doc':current,'payload':payload,'signature':signature}

def schema_fields(kind):
    from .type_specs import fields,LABELS,DICTS
    from .model import schema as pledge_schema
    props=pledge_schema()['properties']['events']['items']['properties'] if kind=='pledge' else {}
    out=[]
    for f in fields(kind):
        if kind=='pledge':
            prop=props[f];typ=next(t for t in prop['type'] if t!='null') if isinstance(prop['type'],list) else prop['type']
            values=[v for v in prop.get('enum',[]) if v is not None]
            if values:typ='enum'
            elif f in ('pledge_start_date','pledge_end_date'):typ='date'
        else:typ,values=DICTS[kind][f]
        out.append({'name':f,'label':LABELS[f],'type':typ,'options':values if typ=='enum' else None,
                    'percent':typ=='ratio' or f.endswith('_ratio')})
    return out

def problem_text(value):
    from .type_specs import LABELS
    raw=value if isinstance(value,str) else value.get('reason',value.get('message',str(value)))
    for code,label in CODE.items():raw=raw.replace(code,label)
    raw=re.sub(r'(?:upload-[A-Za-z0-9-]+|[A-Za-z0-9-]+-event-\d+)/','',raw)
    for f,label in sorted(LABELS.items(),key=lambda x:-len(x[0])):
        raw=re.sub(r'\b'+re.escape(f)+r'\b',label,raw)
    return raw

def validate(payload,ctx,trace=None):
    from .rule_interface import validate_candidate
    from .reliability import inspect
    from .source_cache import session
    from .table_graph import local_only
    with session(),local_only():
        result=validate_candidate(payload,ctx['doc'],ctx['meta']['doc_type'],trace or [])
        rel=inspect(ctx['doc'])
    if not rel['valid']:result={**result,'valid':False,'errors':result.get('errors',[])+['必需原文解析不完整，请先重试失败页']}
    return {**result,'parse_reliability':rel}

def context(user,p):
    ctx=source(user,p['id'],p['run'])
    doc=ctx['doc'];kind=ctx['meta']['doc_type']
    validation=validate(ctx['payload'],ctx,ctx['result'].get('source_trace',[]))
    from .type_specs import LABELS
    transactions=[{'anchor':r['anchor'],'subject':r.get('shareholder',''),'page':r['page']} for r in doc.get('table_structure',{}).get('transactions',[])]
    if kind!='pledge':
        from .rule_interface import inventory
        blocks={b['block_id']:b for page in doc['pages'] for b in page['blocks']}
        transactions=[{'anchor':r['anchor'],'subject':r.get('subject') or r.get('project') or '原文事项','page':blocks[r['anchor']]['page']} for r in inventory(doc,kind) if r['anchor'] in blocks]
    return {'id':p['id'],'run':p['run'],'can_modify':True,'source_signature':ctx['signature'],
            'title':ctx['meta']['title'],'company':ctx['meta'].get('sec_name') or ctx['meta'].get('company'),
            'fields':schema_fields(kind),'payload':ctx['payload'],'validation':public_validation(validation),
            'transactions':transactions,'source_trace':ctx['result'].get('source_trace',[]),
            'pages':[{'page':page['page'],'width':page['width'],'height':page['height'],
                      'blocks':[{k:b.get(k) for k in ('block_id','text','page','bbox','block_type','row','column')} for b in page['blocks'] if b.get('text','').strip()]} for page in doc['pages']],
            'field_labels':LABELS,'new_api_calls':0}

def public_validation(v):
    return {'valid':v['valid'],'issues':list(dict.fromkeys(problem_text(e) for e in v.get('errors',[]))),
            'parse_valid':v.get('parse_reliability',{}).get('valid',False)}

def normalize(edits,ctx):
    """Client supplies values and source IDs; never trust client quotes or pages."""
    from .type_specs import fields
    if not isinstance(edits,list) or not 0<len(edits)<=200:raise ValueError('需保留至少一条事件，每次最多200条')
    blocks={b['block_id']:b for page in ctx['doc']['pages'] for b in page['blocks']}
    specs=schema_fields(ctx['meta']['doc_type']);events=[];seen=set()
    known={e['record_id'] for e in ctx['payload']['events']}
    trace=[]
    for idx,edit in enumerate(edits):
        rid=edit.get('record_id')
        if not isinstance(rid,str) or len(rid)>160 or (rid not in known and not re.fullmatch(r'new-[a-f0-9-]{8,64}',rid)):raise ValueError('事件编号无效')
        if rid in seen:raise ValueError('重复事件编号')
        seen.add(rid);e={'record_id':rid,'null_reasons':{},'evidence':{}}
        values=edit.get('values',{});sources=edit.get('sources',{});reasons=edit.get('null_reasons',{})
        if set(values)!=set(fields(ctx['meta']['doc_type'])):raise ValueError('字段不完整或含有未知字段')
        anchor=edit.get('transaction_anchor','')
        if anchor and anchor not in blocks:raise ValueError('交易行不存在')
        if anchor:
            prior=next((t for t in ctx['result'].get('source_trace',[]) if t.get('record_id')==rid and t.get('transaction_anchor')==anchor),{})
            trace.append({**copy.deepcopy(prior),'record_id':rid,'transaction_anchor':anchor})
        for spec in specs:
            f=spec['name'];v=values[f];ids=sources.get(f,[])
            if not isinstance(ids,list) or len(ids)>200 or any(not isinstance(i,str) or i not in blocks for i in ids):raise ValueError(spec['label']+'：选中了不存在或不属于本公告的原文区块')
            ids=list(dict.fromkeys(ids))
            if v is None:
                why=reasons.get(f)
                if not isinstance(why,str) or not why.strip():raise ValueError(spec['label']+'：请说明留空原因')
                if ids:raise ValueError(spec['label']+'：空值不得携带肯定证据')
                e['null_reasons'][f]=why.strip()[:2000]
            else:
                typ=spec['type']
                if typ in ('integer','number','ratio') or spec['percent']:
                    if isinstance(v,bool):raise ValueError(spec['label']+'：数值格式错误')
                    try:number=Decimal(str(v))
                    except InvalidOperation:raise ValueError(spec['label']+'：数值格式错误')
                    if not number.is_finite() or number<0 or not math.isfinite(float(number)):raise ValueError(spec['label']+'：请输入非负有限数值')
                    if spec['percent']:number/=100
                    if typ=='integer' and number!=number.to_integral_value():raise ValueError(spec['label']+'：必须是整数')
                    v=int(number) if typ=='integer' else float(number)
                elif typ in ('boolean','bool'):
                    if type(v) is not bool:raise ValueError(spec['label']+'：请选择是或否')
                elif not isinstance(v,str) or len(v)>10000:raise ValueError(spec['label']+'：文本格式错误')
                if not ids:raise ValueError(spec['label']+'：请选择原文证据')
                e['null_reasons'][f]=None
            e[f]=v
            e['evidence'][f]={'block_ids':ids,'page':sorted({blocks[i]['page'] for i in ids}),
                              'quotes':[blocks[i]['text'] for i in ids],
                              'table_location':'transaction_anchor='+anchor if anchor else '', 'status':'人工选择原文；待完整复检'}
        events.append(e)
    return {**{k:ctx['payload'][k] for k in ('scope_label','scope_reason')},'events':events},trace

def public_operation(value):
    return {k:value[k] for k in ('operation_id','status','message','run_id','result_status','validation','new_api_calls') if k in value}

def check(user,p):
    ctx=source(user,p['id'],p['run'])
    if p.get('source_signature')!=ctx['signature']:raise ValueError('来源结果已变化，请重新打开处理界面')
    note=p.get('note','')
    if not isinstance(note,str) or not note.strip() or len(note)>2000:raise ValueError('请填写修正说明（不超过2000字）')
    payload,trace=normalize(p.get('events'),ctx);v=validate(payload,ctx,trace)
    value={'operation_id':uuid.uuid4().hex,'actor_id':user['id'],'id':p['id'],'source_run':p['run'],
           'source_signature':ctx['signature'],'payload':payload,'source_trace':trace,'note':note.strip(),
           'status':'checked','kind':'manual_correction','created_at':time.time(),'validation':public_validation(v),'new_api_calls':0}
    store(value)
    return public_operation(value)

def differences(before,after):
    a={e['record_id']:e for e in before['events']};b={e['record_id']:e for e in after['events']};changes=[]
    for rid in sorted(set(a)|set(b)):
        if rid not in a or rid not in b:
            changes.append({'record_id':rid,'action':'added' if rid in b else 'deleted','before':a.get(rid),'after':b.get(rid)});continue
        for f in b[rid]:
            if f in ('record_id','evidence','null_reasons'):continue
            left={'value':a[rid].get(f),'evidence':a[rid].get('evidence',{}).get(f),'null_reason':a[rid].get('null_reasons',{}).get(f)}
            right={'value':b[rid][f],'evidence':b[rid].get('evidence',{}).get(f),'null_reason':b[rid].get('null_reasons',{}).get(f)}
            if left!=right:changes.append({'record_id':rid,'field':f,'before':left,'after':right})
    return changes

def publish(user,value,ctx,payload,trace):
    """Write artifacts first; publish run.json last. Original files never change."""
    started=time.monotonic()
    v=validate(payload,ctx,trace)
    rid=value.setdefault('new_run_id',now().replace(':','').replace('.','')+'-'+uuid.uuid4().hex[:8]);store(value)
    target=ROOT/'runs'/rid
    if (target/'run.json').exists():raise ValueError('修正运行已存在，请读取处理状态')
    target.mkdir(exist_ok=True)
    kind=value['kind'];label='人工修正' if kind=='manual_correction' else '程序修正'
    old=ctx['result'];doc=ctx['doc'];changes=differences(ctx['payload'],payload)
    prov={'source_run_id':value['source_run'],'source_signature':value['source_signature'],
          'actor_id':user['id'],'actor':user['username'],'note':value['note'],'changes':changes,'new_API_calls':0,
          'independent_extraction_quality':'未评测'}
    stages=copy.deepcopy(old['stages'])
    stages['original_final']={**copy.deepcopy(old['stages']['final']),'origin':'来源运行最终结果'}
    stages[kind]={'payload':payload,'validation':v,'source_trace':trace,'origin':label,'changes':changes}
    stages['final']={**copy.deepcopy(stages[kind]),'origin':label+'最终结果'}
    result={**copy.deepcopy(old),'events':payload['events'],'stages':stages,'source_trace':trace,'saved_at':now(),
            'revision':old.get('revision',1)+1,'reviewer':user['username'],'workflow_status':label+'；独立质量未评测',
            'processing':{'mode':'ocr_rules','processing_origin':kind,'requires_semantic_recheck':True,
                          'validation':v,'provenance':prov,'not_independent_accuracy':True,'reliability':v['parse_reliability']}}
    info={'run_id':rid,'announcement_id':value['id'],'doc_type':ctx['meta']['doc_type'],'version':VERSION,
          'mode':'ocr_rules','processing_origin':kind,'replay_of':value['source_run'],
          'source_run_status':ctx['info']['status'],'repair_operation':value['operation_id'],
          'started_at':now(),'status':'running','new_api_calls':0,'provenance':prov}
    if not v['parse_reliability']['valid']:info['status']='partial_failure'
    from .run_artifacts import save
    save(target,info,result,doc,v)
    info.update(finished_at=now(),elapsed_seconds=round(time.monotonic()-started,3))
    if not v['valid']:info.update(errors=v['errors'],error='修正后仍有待处理问题')
    write(target/'provenance.json',prov)
    if source(user,value['id'],value['source_run'])['signature']!=ctx['signature']:raise ValueError('处理期间来源已变化，请重新加载')
    ac.register_run(rid,value['id'])
    # The repair initiator is stored independently from the original task owner.
    with ac.connect() as db:db.execute('UPDATE runs SET owner_id=?,scope=? WHERE id=?',(user['id'],'uploads',rid))
    write(target/'run.json',info)
    value.update(status='completed',run_id=rid,result_status=info['status'],validation=public_validation(v),message='已生成'+label+'记录')
    store(value)
    return public_operation(value)

def commit(user,p):
    with LOCK:
        value=operation(user,p['operation_id'])
        if value['kind']!='manual_correction':raise ValueError('操作类型不符')
        if value['status']=='completed':return public_operation(value)
        if value['status']!='checked' or time.time()-value['created_at']>28800:raise ValueError('检查记录已失效，请重新检查')
        ctx=source(user,value['id'],value['source_run'])
        if value['source_signature']!=ctx['signature']:raise ValueError('来源结果已变化，请重新检查')
        from .operation_audit import operation as audit
        with audit('result_manual_repair',{'id':value['id']}) as receipt:
            output=publish(user,value,ctx,value['payload'],value['source_trace']);receipt.update(output)
        return output

ACTIVE=set()

def assert_session(user):
    with ac.connect() as db:
        row=db.execute('SELECT u.disabled,s.created_at,s.last_seen FROM users u JOIN sessions s ON s.user_id=u.id WHERE u.id=? AND s.token=?',(user['id'],user.get('session',''))).fetchone()
    if not row or row['disabled'] or time.time()-row['created_at']>28800 or time.time()-row['last_seen']>1800:
        raise ac.AccessError('登录已失效，请重新登录',401)

def automatic(user,p):
    key=p.get('request_id')
    if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{32}',key):raise ValueError('无效请求编号')
    with LOCK:
        with database() as db:row=db.execute('SELECT body FROM operations WHERE id=?',(key,)).fetchone()
        if row:
            v=operation(user,key)
            if v['id']!=p['id'] or v['source_run']!=p['run'] or v['actor_id']!=user['id']:raise ValueError('请求编号已使用')
            return public_operation(v)
        ctx=source(user,p['id'],p['run'])
        if p.get('source_signature')!=ctx['signature']:raise ValueError('来源结果已变化，请重新打开处理界面')
        value={'operation_id':key,'actor_id':user['id'],'id':p['id'],'source_run':p['run'],
               'source_signature':ctx['signature'],'note':'使用已有原文与结果自动修复并完整复检',
               'kind':'program_correction','status':'running','created_at':time.time(),'new_api_calls':0,'message':'正在本地修复与复检'}
        ACTIVE.add(key);store(value)
        threading.Thread(target=auto_worker,args=(copy.deepcopy(user),value),daemon=True).start()
    return public_operation(value)

def auto_worker(user,value):
    from .operation_audit import operation as audit
    from .table_graph import local_only
    from .source_cache import session
    try:
        with ac.actor_context(user),audit('result_auto_repair',{'id':value['id']}) as receipt,session(),local_only():
            ctx=source(user,value['id'],value['source_run'])
            if ctx['signature']!=value['source_signature']:raise ValueError('来源结果已变化，请重新处理')
            payload=copy.deepcopy(ctx['payload']);trace=ctx['result'].get('source_trace',[])
            if ctx['meta']['doc_type']=='pledge':
                from .evidence_links import repair
                payload,_=repair(payload,ctx['doc'])
            if not validate(payload,ctx,trace)['valid']:
                from .source_reconstruction import reconstruct
                candidate,candidate_trace,_=reconstruct(ctx['doc'],ctx['meta']['doc_type'])
                if candidate is not None:payload,trace=candidate,candidate_trace
            with LOCK:
                # Re-authenticate the exact initiating session before publication.
                assert_session(user)
                output=publish(user,value,ctx,payload,trace);receipt.update(output)
    except Exception as exc:
        value.update(status='failed',message=str(exc));store(value)
    finally:ACTIVE.discard(value['operation_id'])
