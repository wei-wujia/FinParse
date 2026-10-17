"""Training source-only batch auditing. Never merge transactions by business value."""
import copy,re,json
from decimal import Decimal
from .common import ROOT,read,sha,fingerprint
from .cell_evidence import strict_check as prior_check,repair
from .multitype_refs import expand
from .multitype import validate
from .multitype_structure import norm
from .reference_bounds import bound_request,duplicate_refs
from .source_chunks import merge
from .model_trial import business
VERSION='v1416-source-coverage-1'
INSTRUCTION='''本批按全部主区块检查独立事件。历史计划、当前实际、持股累计和合计不能混为新事件。独立交易行明确为0股时保留该行并标记未实施，不能改为已发生。计划上限保留在shares_raw，范围金额保留原文；只有单一明确值才填标准数值，不能以金额下限当确定成交额。联合体/标包份额不等同联合体成员份额，投标报价不推算实际公司金额。更正前不新增事件；跨页只使用已确认关联。正文重复讲述同一交易只提取一次，context_ids不可新增交易。比例按原文百分比除100，change_ratio必须是本次交易的直接比例，不能借持股前后或历史计划。holding字段引用数据格、单位格和前后组表头；只有截至日不能补实际日期。'''

def requests(packet,parts,kind):
    out=[]
    for request,r,item in zip(packet['requests'],parts,packet['plan']['items']):
        bounded,_=bound_request(request)
        msgs=copy.deepcopy(bounded['messages']);msgs[0]['content']+='\n'+INSTRUCTION
        out.append({**r,**bounded,'messages':msgs,'wire':bounded['response_format']['json_schema']['schema'],
            'focus_ids':item['focus_ids'],'context_ids':item['context_ids']})
    return out

def direct_table_ratio(event,doc):
    bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']};chosen=[bs[x] for x in event['evidence']['change_ratio']['block_ids'] if x in bs]
    value=Decimal(str(event['change_ratio']));candidates=[]
    for tx in doc.get('multitype_structure',{}).get('transactions',[]):
        if tx.get('phase')=='更正前' or tx.get('temporal_scope')=='historical':continue
        row=[bs[x] for x in tx['row_ids'] if x in bs];heads=[bs[x] for x in tx['header_ids'] if x in bs]
        if not any(norm(event['subject_name'])==norm(b['text']) for b in row):continue
        for cell in chosen:
            if cell['block_id'] not in tx['row_ids']:continue
            hs=[h for h in heads if h['column']==cell['column'] and h['block_id'] in event['evidence']['change_ratio']['block_ids']]
            if not any(re.search('增持|减持|变动',h['text']) and ('比例' in h['text'] or '%' in h['text']) for h in hs):continue
            if not any('%' in h['text'] or '%' in cell['text'] for h in hs):continue
            if not re.fullmatch(r'[\d,.%\s]+',cell['text']):continue
            candidate=Decimal(re.sub(r'[,\s%]','',cell['text']))/100
            if abs(candidate-value)<=Decimal('0.00000001'):candidates.append(cell['block_id'])
    return len(set(candidates))==1

def check(payload,doc,kind):
    result=prior_check(payload,doc,kind)
    if kind=='equity':
        for e in payload['events']:
            msg=f'{e["record_id"]}/change_ratio: 缺少本次变动股数所对应的直接比例，前后持股比例不能代替'
            if e['change_ratio'] is not None and msg in result['errors'] and direct_table_ratio(e,doc):result['errors'].remove(msg)
    result['valid']=not result['errors'];return result

def coverage(doc,kind,parts,audits):
    all_ids=[b['block_id'] for p in doc['pages'] for b in p['blocks'] if b['text'].strip()]
    focus=[x for p in parts for x in p.get('focus_ids',all_ids if len(parts)==1 else [])]
    if len(parts)==1:focus=all_ids
    errors=[]
    if set(focus)!=set(all_ids) or len(focus)!=len(set(focus)):errors.append('主区块覆盖缺失或重复')
    trace=[t for a in audits for t in a.get('source_trace',[])];anchors=[t['transaction_anchor'] for t in trace]
    if len(anchors)!=len(set(anchors)):errors.append('跨块重复交易锚点；不静默合并独立响应')
    required={tx['anchor'] for tx in doc.get('multitype_structure',{}).get('transactions',[]) if tx.get('phase')!='更正前' and tx.get('temporal_scope')!='historical'}
    if required-set(anchors):errors.append('已识别交易行遗漏：'+','.join(sorted(required-set(anchors))))
    for a in audits:
        p=next(x for x in parts if x['part']==a['part']);allow=set(p.get('focus_ids',all_ids)) if len(parts)>1 else set(all_ids)
        if any(t['transaction_anchor'] not in allow for t in a.get('source_trace',[])):errors.append(f'第{a["part"]}块上下文事件混入')
    return {'valid':not errors,'errors':errors,'source_blocks':len(all_ids),'source_coverage_once':set(focus)==set(all_ids) and len(focus)==len(set(focus)),
        'recognized_independent_rows':len(required),'matched_rows':len(required&set(anchors)),'missing_anchors':sorted(required-set(anchors)),
        'event_anchors':anchors,'duplicate_anchors':sorted({x for x in anchors if anchors.count(x)>1}),
        'prose_exhaustiveness_verified':False,'notice':'已识别表格行覆盖检查不是全文事件完整性保证；正文事件仍需开发检查及业务复核'}

def audit(folder,doc,kind,parts):
    audits=[];missing=[]
    for r in parts:
        p=folder/f'part-{r["part"]}'/'received.json'
        if not p.exists():missing.append(r['part']);continue
        response=read(p)['response'];raw=fixed=None;trace=[];changes=[];unresolved=[]
        raw_check={'valid':False,'errors':[],'review_flags':[]};fixed_check=copy.deepcopy(raw_check);duplicates=[]
        try:
            wire=json.loads(response['text']);duplicates=duplicate_refs(wire);raw,trace=expand(wire,r['document'],kind,r['wire'],r['aliases'])
            raw_check=check(raw,doc,kind);raw_check['errors']+=duplicates;raw_check['valid']=not raw_check['errors']
            fixed,changes,unresolved=repair(raw,doc,kind,trace);fixed_check=check(fixed,doc,kind)
            assert business(raw,kind)==business(fixed,kind)
        except Exception as exc:raw_check={'valid':False,'errors':[str(exc)[:3000]],'review_flags':[]};fixed_check=copy.deepcopy(raw_check)
        a={'part':r['part'],'raw_payload':raw,'raw_validation':raw_check,'reference_repaired_payload':fixed,'reference_repaired_validation':fixed_check,
            'source_trace':trace,'reference_repairs':changes,'unresolved_candidates':unresolved,'duplicate_reference_normalizations':duplicates,
            'business_values_unchanged':True,'source_receipt':str(p.relative_to(ROOT)),'source_receipt_sha256':sha(p),
            'field_repair_status':'not_requested','new_model_field_changes':[]}
        audits.append(a)
    cv=coverage(doc,kind,parts,audits);payload=None;trace=[];validation={'valid':False,'errors':['存在缺块或字段证据未通过'],'review_flags':[]}
    if not missing and all(a['reference_repaired_validation']['valid'] for a in audits):
        try:payload,trace=merge([(a['reference_repaired_payload'],a['source_trace']) for a in audits]);validation=check(payload,doc,kind)
        except Exception as exc:validation={'valid':False,'errors':[str(exc)],'review_flags':[]}
    validation['errors']+=cv['errors'];validation['valid']=not validation['errors']
    return {'version':'1.4.16','part_audits':audits,'payload':payload,'source_trace':trace,'coverage':cv,'missing_parts':missing,
        'received_parts':len(audits),'total_parts':len(parts),'validation':validation,'raw_valid':not missing and bool(audits) and all(a['raw_validation']['valid'] for a in audits) and cv['valid'],
        'status':'checks_passed_pending_business_review' if validation['valid'] else 'awaiting_parts' if missing else 'validation_failed',
        'business_values_unchanged':True,'business_quality_accepted':False,'independent_accuracy':False,
        'audit_path':str(folder.relative_to(ROOT)),'origin':'live_bailian','model_inference':True}
