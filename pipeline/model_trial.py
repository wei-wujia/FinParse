"""Single-attempt live acceptance; immutable raw vs reference-only repair."""
import copy,json
from collections import Counter
import jsonschema
from .common import ROOT,CONFIG,read,write,sha,fingerprint,now,load_document
from .provider import BailianClient
from .multitype_refs import build,expand
from .multitype_structure import enrich
from .source_chunks import plan,public_plan,merge
from .multitype_evidence import repair_amount_refs
from .type_specs import fields
VERSION='v143-small-live-1'

def compact_schema(schema):
    """Intern identical repeated array schemas; never change enum/type constraints."""
    s=copy.deepcopy(schema);counts=Counter();objects={}
    def count(x):
        if isinstance(x,dict):
            if x.get('type')=='array':
                key=json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'));counts[key]+=1;objects[key]=x
            for v in x.values():count(v)
        elif isinstance(x,list):
            for v in x:count(v)
    count(s)
    defs=s.setdefault('$defs',{});chosen={}
    for key,n in counts.items():
        name='L'+str(len(chosen));ref={'$ref':'#/$defs/'+name}
        if n>1 and len(key)>len(json.dumps(ref))+20:
            chosen[key]=ref;defs[name]=copy.deepcopy(objects[key])
    def replace(x):
        if isinstance(x,dict):
            key=json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'))
            if key in chosen:return copy.deepcopy(chosen[key])
            return {k:(v if k=='$defs' else replace(v)) for k,v in x.items()}
        if isinstance(x,list):return [replace(v) for v in x]
        return x
    return replace(s)

def trial_requests(doc,kind):
    cfg=copy.deepcopy(CONFIG['llm']);cfg.update(compact_transport=True,max_output_tokens=2400 if kind=='equity' else 3000)
    # Large project batches retain the established per-part output allowance.
    if kind=='bid' and len(doc.get('multitype_structure',{}).get('transactions',[]))>2:cfg['max_output_tokens']=12000
    def builder(d,k,focus=None):
        msgs,s,aliases=build(d,k,focus);return msgs,compact_schema(s),aliases
    rs=plan(doc,kind,builder,cfg['max_input_tokens'],cfg);client=BailianClient(config=cfg)
    for r in rs:
        r['request_bytes']=len(json.dumps(client.build_body(r['messages'],r['response_format']),ensure_ascii=False,separators=(',',':')).encode())
        r['reserved_tokens']=r['request_bytes']+cfg['max_output_tokens']
    return cfg,rs

def business(payload,kind):
    if payload is None:return None
    return {'scope_label':payload['scope_label'],'scope_reason':payload['scope_reason'],'events':[{k:e[k] for k in ['record_id']+fields(kind)+['null_reasons']} for e in payload['events']]}

def audit_response(response,r,kind,folder):
    from .multitype import validate
    before=after=None;trace=[];fixes=[]
    raw_check={'valid':False,'errors':[],'review_flags':[]};after_check=copy.deepcopy(raw_check)
    try:
        raw=json.loads(response['text']);before,trace=expand(raw,r['document'],kind,r['wire'],r['aliases'])
        raw_check=validate(before,r['document'],kind)
        after,fixes=repair_amount_refs(before,r['document'],trace) if kind=='bid' else (copy.deepcopy(before),[])
        assert business(before,kind)==business(after,kind),'禁止引用修复改变业务字段'
        after_check=validate(after,r['document'],kind)
    except (ValueError,TypeError,jsonschema.ValidationError,KeyError) as exc:
        raw_check={'valid':False,'errors':[str(exc)[:2400]],'review_flags':[]};after_check=copy.deepcopy(raw_check)
    output={'raw_payload':before,'raw_validation':raw_check,'reference_repaired_payload':after,'reference_repaired_validation':after_check,'reference_repairs':fixes,'source_trace':trace,'business_values_unchanged':business(before,kind)==business(after,kind),'new_repair_HTTP_calls':0}
    write(folder/'raw_expanded.json',{'payload':before,'validation':raw_check})
    write(folder/'reference_repaired.json',{'payload':after,'validation':after_check,'changes':fixes,'business_values_unchanged':output['business_values_unchanged']})
    write(folder/'audit.json',output);return output

def extract(doc,kind,checkpoint,progress):
    from .legacy_live import preflight,reserve_slot,status
    from .multitype import validate
    aid=doc['document']['announcement_id'];load_document(aid,training_only=True)
    cfg,rs=trial_requests(doc,kind)
    key=fingerprint({'version':VERSION,'source':doc['source_sha256'],'requests':[{'messages':r['messages'],'schema':r['wire']} for r in rs],'config':cfg,'code':{n:sha(ROOT/'pipeline'/n) for n in ('model_trial.py','multitype_refs.py','multitype.py','multitype_structure.py','equity_constraints.py','multitype_evidence.py','source_chunks.py','provider.py')}})
    folder=ROOT/'cache/live_trial_v143'/key;folder.mkdir(parents=True,exist_ok=True);write(folder/'plan.json',public_plan(rs))
    pending=[r for r in rs if not (folder/f'part-{r["part"]}'/'response.json').exists()]
    if pending:
        preflight(aid);gate=BailianClient(config=cfg).preflight();window=status()
        if len(pending)>window['request_slots_remaining']:raise PermissionError('本轮单次试跑槽位不足，未发送')
        if gate.get('local_reservation_limit_enforced',True) and sum(r['reserved_tokens'] for r in pending)>gate['local_conservative_remaining']:raise PermissionError('全部未完成分块预留超过可核验保守余额，未发送；历史账本保持占用')
    outputs=[];audits=[];parts=[];new_calls=0
    for r in rs:
        pf=folder/f'part-{r["part"]}';p=pf/'response.json'
        if p.exists():response=read(p);progress('缓存回放已收到HTTP响应，不重复调用')
        else:
            write(pf/'request.json',{'messages':r['messages'],'response_format':r['response_format'],'config':cfg,'source_sha256':doc['source_sha256'],'reserved_tokens':r['reserved_tokens'],'single_attempt':True})
            slot=reserve_slot(aid,key+f'-part{r["part"]}',0)
            try:response=BailianClient(config=cfg).request(r['messages'],r['response_format'],batch=True)
            except Exception as exc:
                write(pf/'error.json',{'time':now(),'slot':slot,'error':f'{type(exc).__name__}: {exc}'});raise
            write(p,response);new_calls+=1
        outputs.append(response);checkpoint({'cache_key':key,'responses':outputs,'parts_received':len(outputs)})
        audit=audit_response(response,r,kind,pf);audits.append(audit)
        if audit['reference_repaired_validation']['valid']:parts.append((audit['reference_repaired_payload'],audit['source_trace']))
    payload=None;validation={'valid':False,'errors':['存在未通过分块，保留原始输出与修复候选'],'review_flags':[]}
    if len(parts)==len(rs):payload,trace=merge(parts);validation=validate(payload,doc,kind)
    else:trace=[i for a in audits for i in a['source_trace']]
    raw_checks=[a['raw_validation'] for a in audits]
    result={'mode':'live_small_batch','status':'completed' if validation['valid'] else 'failed','payload':payload,'validation':validation,'responses':outputs,'new_api_calls':new_calls,'cache_key':key,'model':cfg['model'],'prompt_version':VERSION,'chunk_plan':public_plan(rs),'source_trace':trace,'normalizations':[i for a in audits for i in a['reference_repairs']],'raw_valid':all(a['valid'] for a in raw_checks),'raw_checks':raw_checks,'part_audits':audits,'raw_events':sum(len(a['raw_payload']['events']) for a in audits if a['raw_payload']),'business_values_unchanged':all(a['business_values_unchanged'] for a in audits),'repair_requests':0,'notice':'真实模型原始输出与仅引用修复分别保存；修复不改业务值；本轮不自动追加模型修复请求，不代表独立准确率'}
    write(folder/'validated.json',result);return result
