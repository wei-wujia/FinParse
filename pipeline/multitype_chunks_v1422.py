"""Sequential chunks with durable received responses, bounded repair and strict merge."""
import copy,json,re
import jsonschema
from .common import ROOT,CONFIG,read,write,sha,fingerprint,now
from .provider import BailianClient
from .multitype_refs import expand,project_rows
from .model_source_context import build
from .multitype_structure import enrich
from .source_chunks import plan,public_plan,merge
VERSION='v1422-live-source-chunks-1'
def repair_guard(original,repaired,errors,kind,required_aliases):
    from .type_specs import fields
    if not isinstance(original,dict) or not isinstance(original.get('events'),list):return ['原响应无合法业务结构，修复候选不能自动视为成功']
    if original.get('scope_label')!=repaired.get('scope_label'):return ['修复改变公告范围，须复核']
    old={e.get('transaction_anchor'):e for e in original['events']};new={e.get('transaction_anchor'):e for e in repaired.get('events',[])}
    if len(old)!=len(original['events']) or len(new)!=len(repaired.get('events',[])):return ['修复锚点不唯一']
    if set(old)-set(new) or set(new)-set(old)-set(required_aliases):return ['修复删除独立行或增加未许可交易锚点']
    allowed={f for f in fields(kind) if any(re.search(r'(?<![\w])'+re.escape(f)+r'\s*:',error) for error in errors)}
    for anchor in set(old)&set(new):
        for f in fields(kind):
            if f not in old[anchor]:return ['原响应缺少业务字段，无法证明仅修复证据']
            if f not in allowed and old[anchor][f]!=new[anchor].get(f):return [f'修复改变未许可字段 {f}']
    return []
def prepare(doc,kind,max_bytes=None):
    d=doc if doc.get('multitype_structure') else enrich(doc,kind)
    cfg=copy.deepcopy(CONFIG['llm']);cfg['max_output_tokens']=12000 if kind=='bid' else 5000
    return plan(d,kind,build,max_bytes or cfg['max_input_tokens'],cfg)
def extract(doc,kind,checkpoint,progress):
    from .legacy_live import preflight,reserve_slot,status
    from .source_quality import check as validate
    from .multitype_evidence import repair_amount_refs
    requests=prepare(doc,kind);checkpoint({'chunk_plan':public_plan(requests),'responses':[]})
    cfg=copy.deepcopy(CONFIG['llm']);cfg['max_output_tokens']=12000 if kind=='bid' else 5000;client=BailianClient(config=cfg)
    signature={n:sha(ROOT/'pipeline'/n) for n in ('multitype.py','multitype_refs.py','multitype_structure.py','source_chunks.py','multitype_chunks_v1422.py','equity_constraints.py','multitype_evidence.py','type_specs.py','model_source_context.py','source_quality.py','model_sources.py','bid_proofs.py','equity_sources.py')}
    key=fingerprint({'version':VERSION,'source':doc['source_sha256'],'requests':[{'messages':r['messages'],'schema':r['wire']} for r in requests],'config':cfg,'code':signature})
    folder=ROOT/'cache/multitype_chunks'/key;folder.mkdir(parents=True,exist_ok=True);write(folder/'plan.json',public_plan(requests))
    missing=[r for r in requests if not (folder/f'part-{r["part"]}-response-0.json').exists()]
    if missing:
        preflight(doc['document']['announcement_id']);gate=client.preflight();window=status()
        # Reserve consideration for one bounded repair per missing part. Never start an unaffordable batch.
        if len(missing)*2>window['request_limit']-window['requests_used']:raise PermissionError('分块及最多一次修复所需请求槽位不足；未发起新请求')
        budget=sum(r['request_bytes']+cfg['max_output_tokens']+cfg['max_input_tokens']+cfg['max_output_tokens'] for r in missing)
        if gate.get('local_reservation_limit_enforced',True) and budget>gate['local_conservative_remaining']:raise PermissionError('分块最坏预留超过可核验本地剩余额度；未发起新请求')
    parts=[];outputs=[];changes=[];new_calls=0
    for r in requests:
        msgs=r['messages'];fmt=r['response_format'];payload=None;validation=None;original=None;first_errors=[]
        for attempt in range(2):
            p=folder/f'part-{r["part"]}-response-{attempt}.json'
            if p.exists():response=read(p);progress(f'分块{r["part"]}/{r["parts"]}读取已收到响应')
            else:
                preflight(doc['document']['announcement_id']);slot=reserve_slot(doc['document']['announcement_id'],key+f'-part{r["part"]}',attempt)
                write(folder/f'part-{r["part"]}-request-{attempt}.json',{'messages':msgs,'response_format':fmt,'version':VERSION,'model_parameters':cfg})
                progress(f'分块{r["part"]}/{r["parts"]} '+('真实抽取' if attempt==0 else '一次错误修复'))
                try:response=client.request(msgs,fmt,batch=True)
                except Exception as exc:write(folder/f'part-{r["part"]}-error-{attempt}.json',{'time':now(),'slot':slot,'error':f'{type(exc).__name__}: {exc}'});raise
                write(p,response);new_calls+=1
            outputs.append(response);checkpoint({'cache_key':key,'chunk_plan':public_plan(requests),'completed_parts':len(parts),'responses':outputs})
            try:
                raw=json.loads(response['text']);payload,trace=expand(raw,r['document'],kind,r['wire'],r['aliases']);normal=[]
                if kind=='bid':payload,normal=repair_amount_refs(payload,r['document'],trace)
                validation=validate(payload,r['document'],kind)
                if attempt==1:
                    guard=repair_guard(original,raw,first_errors,kind,[a for a,i in r['aliases'].items() if i in project_rows(r['document'])])
                    if guard:validation['errors']+=guard;validation['valid']=False
            except jsonschema.ValidationError as exc:validation={'valid':False,'errors':['Schema '+ '/'.join(map(str,exc.path))+': '+exc.message],'review_flags':[]}
            except (ValueError,TypeError) as exc:validation={'valid':False,'errors':[str(exc)[:1600]],'review_flags':[]}
            write(folder/f'part-{r["part"]}-validation-{attempt}.json',{'validation':validation,'raw_payload':response['text'],'expanded':payload})
            if validation['valid']:changes+=normal;parts.append((payload,trace));break
            if attempt==0:
                try:original=json.loads(response['text'])
                except ValueError:original=None
                first_errors=list(validation['errors'])
            msgs=r['messages']+[{'role':'user','content':'只根据该分块原文修正这些校验错误，不猜其他块答案：'+json.dumps(validation['errors'],ensure_ascii=False)}]
        if not validation['valid']:
            result={'mode':'live_partitioned' if len(requests)>1 else 'live','status':'failed','payload':None,'validation':validation,'responses':outputs,'new_api_calls':new_calls,'cache_key':key,'chunk_plan':public_plan(requests),'notice':'分块失败，已收到响应保留；不能展示完整成功'};write(folder/'validated.json',result);return result
    payload,trace=merge(parts)
    if payload['scope_label']=='目标公告' and not payload['events']:raise ValueError('全公告目标零事件，须复核')
    required=set(project_rows(doc)) if kind=='bid' else set();anchors={r['transaction_anchor'] for r in trace}
    if required and required!=anchors:raise ValueError('合并后项目覆盖缺失或新增非交易行，须复核')
    validation=validate(payload,doc,kind)
    result={'mode':'live_partitioned' if len(requests)>1 else 'live','status':'completed' if validation['valid'] else 'failed','payload':payload,'validation':validation,'responses':outputs,'normalizations':changes,'source_trace':trace,'new_api_calls':new_calls,'model':cfg['model'],'prompt_version':VERSION,'cache_key':key,'chunk_plan':public_plan(requests),'notice':'真实分块模型候选；跨块冲突不自动覆盖，待业务验收'}
    write(folder/'validated.json',result);return result
