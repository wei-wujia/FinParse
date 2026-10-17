"""Post-receipt review; original request plans and original audits remain frozen."""
import copy,re
from .model_coverage import check as first_check,coverage
from .cell_evidence import repair,candidates,field_headers,value_of,covers
from .multitype import set_field
from decimal import Decimal
from .multitype_evidence import repair_amount_refs
from .model_trial import business
from .source_chunks import merge
from .multitype_structure import norm
VERSION='v1416-post-receipt-2'

def holding_candidates(event,field,doc):
    """Also recognize explicit 姓名 headers; geometry and value still must match."""
    bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']};selected=[bs[i] for i in event['evidence'][field]['block_ids'] if i in bs];found=[]
    for b in selected:
        if b['block_type']!='table_cell':continue
        cells=[c for c in bs.values() if c['block_type']=='table_cell' and c['page']==b['page'] and c['table_index']==b['table_index']]
        header_cells=[c for c in cells if not re.fullmatch(r'[\d,.%％]+',norm(c['text']))]
        heads=field_headers(field,b,header_cells)
        if not heads:continue
        v=value_of(b,heads,field)
        if v is None or abs(v-Decimal(str(event[field])))>Decimal('0.00000001'):continue
        names=[c for c in cells if norm(c['text'])==norm(event['subject_name']) and c['bbox'][1]<=(b['bbox'][1]+b['bbox'][3])/2<=c['bbox'][3]]
        if len(names)!=1:continue
        nh=[h for h in cells if norm(h['text']) in ('姓名','股东名称','股东姓名','增持主体','减持主体') and covers(h,names[0])]
        if len(nh)!=1:continue
        found.append([b]+heads+names+nh)
    return found

def explicit_after(event,doc):
    """No inference: both existing values must quote the unique explicit after column."""
    for field in ('holding_after','holding_ratio_after'):
        if event[field] is None:continue
        cs=holding_candidates(event,field,doc) or candidates(event,field,doc,{})
        if len(cs)!=1 or not {b['block_id'] for b in cs[0]}.issubset(event['evidence'][field]['block_ids']):return False
    return True

def check(payload,doc,kind):
    result=first_check(payload,doc,kind)
    if kind=='equity':
        problem='未实施事件不得推定变动后持股'
        es=[e for e in payload['events'] if e['event_status']=='未实施' and (e['holding_after'] is not None or e['holding_ratio_after'] is not None)]
        if problem in result['errors'] and es and all(explicit_after(e,doc) for e in es):result['errors'].remove(problem)
        bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
        for e in payload['events']:
            if e['shares']==0 and e['event_status'] in ('已发生','已完成'):
                selected=[bs[i] for i in e['evidence']['shares']['block_ids'] if i in bs]
                if any(b['block_type']=='table_cell' and norm(b['text'])=='0' for b in selected):
                    result['errors'].append(f'{e["record_id"]}/event_status: 本次交易行明确0股，不能标记实际已发生或已完成')
            if not e['counterparty']:continue
            selected=[b['text'] for i in e['evidence']['counterparty']['block_ids'] if (b:=bs.get(i))]
            named=[t for t in selected if norm(e['counterparty']) in norm(t)]
            if named and all('一致行动人' in t for t in named) and not any(re.search('受让方|转让方|买方|卖方|甲方|乙方',t) for t in named):
                result['errors'].append(f'{e["record_id"]}/counterparty: 一致行动人名称不能直接证明本次交易对方')
    result['errors']=list(dict.fromkeys(result['errors']));result['valid']=not result['errors'];return result

def same_value(payload,doc,kind,trace):
    fixed,changes,pending=repair(payload,doc,kind,trace)
    if kind=='equity':
        for e in fixed['events']:
            for field in ('holding_before','holding_after','holding_ratio_before','holding_ratio_after'):
                if e[field] is None:continue
                cs=holding_candidates(e,field,doc)
                if len(cs)!=1:continue
                ids=[b['block_id'] for b in cs[0]];before=copy.deepcopy(e['evidence'][field])
                if ids==before['block_ids']:continue
                reason=e['null_reasons'][field];set_field(e,field,e[field],cs[0]);e['null_reasons'][field]=reason
                changes.append({'record_id':e['record_id'],'field':field,'value':e[field],'before':before,'after':copy.deepcopy(e['evidence'][field]),
                    'business_value_unchanged':True,'candidate_count':1,'method':VERSION,'reason':'姓名列、数字行、前后分组与单位叶表头坐标唯一对应，不改数值'})
    if kind=='bid':
        old=copy.deepcopy(fixed);fixed,cs=repair_amount_refs(fixed,doc,trace)
        for before,after in zip(old['events'],fixed['events']):after['null_reasons']=copy.deepcopy(before['null_reasons'])
        changes+=cs
    assert business(payload,kind)==business(fixed,kind)
    return fixed,changes,pending

def prose_duplicates(doc,kind,audits):
    """Flag, never merge, repeated agreement narratives across chunks."""
    if kind!='equity':return []
    bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']};groups={}
    for a in audits:
        traces={t['record_id']:t for t in a['source_trace']}
        for e in (a.get('reference_repaired_payload') or {}).get('events',[]):
            anchor=bs.get(traces[e['record_id']]['transaction_anchor'])
            if e['event_type']!='协议转让' or not e['subject_name'] or not e['shares'] or not anchor or anchor['block_type']=='table_cell':continue
            k=(norm(e['subject_name']),e['direction'],e['shares'])
            groups.setdefault(k,[]).append({'part':a['part'],'record_id':e['record_id'],'anchor':anchor['block_id'],'counterparty':e['counterparty']})
    return [g for g in groups.values() if len({x['part'] for x in g})>1]

def combine(d,doc,parts,audits):
    result=copy.deepcopy(d);result['part_audits']=audits
    cv=coverage(doc,d['doc_type'],parts,audits);suspected=prose_duplicates(doc,d['doc_type'],audits)
    if suspected:cv['errors'].append('跨块协议交易叙述可能重复；保留独立响应，须确认来源关系，未按数值合并')
    cv['suspected_prose_duplicates']=suspected;cv['valid']=not cv['errors']
    payload=None;trace=[];validation={'valid':False,'errors':['存在缺块或字段证据未通过'],'review_flags':[]}
    if len(audits)==len(parts) and all(a['reference_repaired_validation']['valid'] for a in audits):
        payload,trace=merge([(a['reference_repaired_payload'],a['source_trace']) for a in audits]);validation=check(payload,doc,d['doc_type'])
        if payload['scope_label']=='目标公告' and not payload['events']:validation['errors'].append('完整目标公告零事件，须复核')
    validation['errors']+=cv['errors'];validation['valid']=not validation['errors']
    result.update(payload=payload,source_trace=trace,coverage=cv,validation=validation,
        status='checks_passed_pending_business_review' if validation['valid'] else 'validation_failed',
        audit_version=VERSION,business_quality_accepted=False,independent_accuracy=False)
    return result
