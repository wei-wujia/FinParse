"""Physical transfer rows and numbered contract roles; source only, no reviewed labels."""
import copy,re
from decimal import Decimal
from .multitype_structure import norm
from .equity_sources import tables,identity_names,unique,table_candidates,HOLD
from .source_review import blocks
from .source_cache import source_lookup
from .cell_evidence import covers,value_of
from .multitype import blank_event,set_field

VERSION='agreement-source-1.6.12'
NUM=r'\d[\d,]*(?:\.\d+)?'

@source_lookup
def parties(doc):
    out=[]
    for b in blocks(doc).values():
        if b['block_type']=='table_cell':continue
        m=re.fullmatch(r'([甲乙丙丁]方\d*)\((转让方|受让方|担保方)\d*\)[：:]([^。；]{2,70})',norm(b['text']))
        if m:out.append({'label':m[1],'role':m[2],'name':m[3],'refs':[b]})
    # Ambiguous repeated labels/names are not a unique contract binding.
    if len({p['label'] for p in out})!=len(out) or len({p['name'] for p in out})!=len(out):return []
    return out

def role_candidates(event,doc):
    ns=identity_names(event.get('subject_name'),doc)
    return [{'value':p['role'],'refs':unique(p['refs']+ns[p['name']]),'relation':'explicit_numbered_contract_party'} for p in parties(doc) if p['name'] in ns]

@source_lookup
def transfer_tables(doc):
    """Paired sender/recipient columns with direct units and totals; no holdings subtraction."""
    result=[];ps=parties(doc)
    if not ps:return result
    for key,local in tables(doc).items():
        sides={}
        for role,word in (('转让方','转让'),('受让方','受让')):
            nh=[h for h in local if norm(h['text'])==role]
            qh=[h for h in local if re.fullmatch(word+r'(?:股份|股数|数量)\((?:万|亿)?股\)',norm(h['text']))]
            if len(nh)!=1 or len(qh)!=1:break
            rh=[h for h in local if h['row']==qh[0]['row'] and h['bbox'][0]>=qh[0]['bbox'][2]-.5 and re.fullmatch(r'占(?:公司)?总股本比例(?:\(%\))?',norm(h['text']))]
            rh=sorted(rh,key=lambda h:h['bbox'][0])[:1]
            if len(rh)!=1:break
            entries=[];totals=[]
            for c in local:
                if not covers(qh[0],c):continue
                v=value_of(c,[qh[0]],'shares')
                if v is None:continue
                y=(c['bbox'][1]+c['bbox'][3])/2
                owners=[b for b in local if b['row']>nh[0]['row'] and b['column']==nh[0]['column'] and b['bbox'][1]<=y<=b['bbox'][3] and b['text'].strip()]
                ratio=[b for b in local if b['row']==c['row'] and covers(rh[0],b)]
                if len(owners)!=1 or len(ratio)!=1:continue
                rv=value_of(ratio[0],rh,'change_ratio')
                if rv is None:continue
                n=owners[0];rr=unique([c,qh[0],ratio[0],rh[0],n,nh[0]])
                if norm(n['text']) in ('合计','总计','/'):
                    totals.append({'value':v,'ratio':rv,'refs':rr,'cell':c});continue
                names=identity_names(norm(n['text']),doc)
                matched=[p for p in ps if p['role']==role and p['name'] in names]
                if len(matched)!=1:continue
                party=matched[0]
                entries.append({'value':v,'ratio':rv,'cell':c,'owner':n,'party':party,'refs':unique(rr+party['refs']+names[party['name']])})
            sides[role]={'entries':entries,'totals':totals,'headers':[nh[0],qh[0],rh[0]]}
        if set(sides)!={'转让方','受让方'}:continue
        send,recv=sides['转让方'],sides['受让方']
        if not send['entries'] or not recv['entries'] or len(send['totals'])!=1 or len(recv['totals'])!=1:continue
        # Sums are validation only, never extracted amounts or allocated shares.
        total=send['totals'][0]['value']
        if total!=recv['totals'][0]['value'] or any(sum(x['value'] for x in side['entries'])!=total for side in (send,recv)):continue
        if {x['party']['name'] for x in send['entries']}!={p['name'] for p in ps if p['role']=='转让方'}:continue
        if len({x['owner']['block_id'] for x in send['entries']})!=len(send['entries']):continue
        result.append({'key':key,'sides':sides,'parties':ps,'total':total})
    return result

def clause_matches(doc,pattern):
    from .field_quality import clause_groups
    out=[]
    for group in clause_groups(list(blocks(doc).values())):
        text='';positions=[]
        for b in group:
            start=len(text);text+=norm(b['text']);positions.append((start,len(text),b))
        for m in re.finditer(pattern,text):out.append((m,[b for a,z,b in positions if a<m.end() and z>m.start()]))
    return out

@source_lookup
def views(doc):
    # A report may repeat conditional agreement terms after actual completion.
    # Those terms must not downgrade an explicitly completed transfer to planned.
    from business_relations import completed_transfer_proofs
    if completed_transfer_proofs(doc):return []
    ts=transfer_tables(doc)
    # Multiple agreements/tables require explicit occurrence links, not value deduplication.
    if len(ts)!=1:return []
    t=ts[0];send=t['sides']['转让方'];recv=t['sides']['受让方'];out=[]
    receivers={r['party']['name'] for r in recv['entries']}
    entries=[('转让方',r) for r in send['entries']]
    if len(receivers)==1 and len({r['owner']['block_id'] for r in recv['entries']})==1:
        # A sole vertically merged recipient plus an explicit recipient total.
        r={**recv['entries'][0],**recv['totals'][0]}
        r['refs']=unique(recv['totals'][0]['refs']+recv['entries'][0]['refs'])
        entries.append(('受让方',r))
    else:entries += [('受让方',r) for r in recv['entries']]
    methods=clause_matches(doc,r'权益变动时间为[^。；]{1,100}过户登记手续完成之日[；;]权益变动方式为协议转让')
    if len(methods)!=1:return []
    time_match,time_refs=methods[0]
    prices=clause_matches(doc,r'标的股份每股转让价格为人民币('+NUM+r')元')
    totals=clause_matches(doc,r'股份转让总价款合计为人民币('+NUM+r')元')
    for role,r in entries:
        e=blank_event('equity','source-transfer-'+r['cell']['block_id']);e['source_anchor']=r['cell']['block_id']
        p=r['party'];refs=r['refs'];name_refs=unique(p['refs']+[r['owner']]+identity_names(p['name'],doc).get(norm(r['owner']['text']),[]))
        def put(f,v,rr):set_field(e,f,v,unique(rr));e['null_reasons'][f]=None
        put('subject_name',p['name'],name_refs);put('subject_role',role,p['refs'])
        for f,v in (('event_type','协议转让'),('change_method','协议转让'),('direction','转让' if role=='转让方' else '受让'),('event_status','拟发生')):put(f,v,refs+time_refs)
        context=[b for b in refs if b['block_type']!='table_cell' or not re.fullmatch(NUM+r'%?',norm(b['text']))]
        share_refs=unique([r['cell']]+context)
        ratios=[b for b in refs if b['block_type']=='table_cell' and b['row']==r['cell']['row'] and '%' in b['text'] and any(covers(h,b) for h in t['sides'][role]['headers'] if '比例' in h['text'])]
        if len(ratios)!=1:return []
        ratio_refs=unique(ratios+context)
        put('shares',float(r['value']),share_refs);put('shares_raw',r['cell']['text'],share_refs)
        put('change_ratio',float(r['ratio']),ratio_refs);put('ratio_denominator','公司总股本',ratio_refs)
        put('date_raw',''.join(b['text'] for b in time_refs),time_refs);put('date_kind','条件日期',time_refs)
        for f in ('date_start','date_end'):e['null_reasons'][f]='原文明示以完成股份过户登记手续为条件；协议签署日、报告签署日不是实际过户日，未披露确定公历端点'
        other=[x['name'] for x in t['parties'] if x['role']==('受让方' if role=='转让方' else '转让方')]
        put('counterparty','、'.join(other),[b for x in t['parties'] if x['name'] in other for b in x['refs']])
        if len(prices)==1:
            m,rr=prices[0];put('price',float(Decimal(m[1].replace(',',''))),rr+p['refs']);put('currency','CNY',rr+p['refs'])
        if role=='转让方':amounts=clause_matches(doc,re.escape(p['label'])+r'转让价款为('+NUM+r')元')
        else:amounts=totals if len(receivers)==1 else []
        if len(amounts)==1:
            m,rr=amounts[0];put('amount',float(Decimal(m[1].replace(',',''))),rr+p['refs'])
        for f in HOLD:
            cs=table_candidates(e,f,doc)
            if len(cs)==1:put(f,float(cs[0]['value']),cs[0]['refs'])
            elif role=='受让方':e['null_reasons'][f]='转入股份及比例只证明本次受让数量；原文没有独立披露该受让方变动前后全部持股，不推定为0或等于受让股份'
        e['agreement_binding']={'version':VERSION,'table_key':list(t['key']),'party_label':p['label'],'source_ids':[b['block_id'] for b in refs],'agreed_not_executed':True,'duplicate_sides_not_additive':True}
        out.append(e)
    return out

def candidates(event,field,doc):
    if field not in ('shares','change_ratio','price','amount'):return []
    ns=identity_names(event.get('subject_name'),doc);bs=blocks(doc);result=[]
    for e in views(doc):
        if e['subject_name'] not in ns or e['subject_role']!=event.get('subject_role') or e.get(field) is None:continue
        rr=[bs[i] for i in e['evidence'][field]['block_ids']]
        item={'value':Decimal(str(e[field])),'refs':rr,'source_anchor':e['source_anchor'],'raw':e['shares_raw'],'denominator':'公司总股本','relation':'explicit_named_agreement'}
        if field in ('shares','change_ratio'):item['cell']=bs[e['source_anchor']]
        result.append(item)
    return result

def cited_role(event,doc):
    ids=set(event['evidence']['subject_role']['block_ids'])
    return next(([b['block_id'] for b in p['refs']] for p in role_candidates(event,doc) if p['value']==event.get('subject_role') and {b['block_id'] for b in p['refs']}<=ids),None)

def consolidate(audits,doc):
    """Build source-program views, retain every raw candidate and its disposition."""
    source=views(doc)
    if not source:return None,[],[]
    bs=blocks(doc);dispositions=[];trace=[]
    for a in audits:
        payload=a.get('raw_payload')
        if not payload:
            dispositions.append({'part':a['part'],'action':'rejected_unexpandable_raw_output','original_errors':a.get('raw_validation',{}).get('errors',[]),'source_receipt':a.get('source_receipt'),'reason':'原响应协议失败保留；最终候选来自完整原文独立交易表及合同角色，不冒充成功展开'})
            continue
        for e in payload['events']:
            ns=identity_names(e.get('subject_name'),doc)
            matched=[s for s in source if s['subject_name'] in ns and s['subject_role']==e.get('subject_role')]
            if not matched:
                # A glossary collective is a source definition, never another person event.
                combined=norm(e.get('subject_name') or '')
                matched=[s for s in source if s['subject_role']=='转让方' and s['subject_name'] in combined]
            dispositions.append({'part':a['part'],'record_id':e['record_id'],'original_anchor':next((x['transaction_anchor'] for x in a.get('raw_source_trace',[]) if x['record_id']==e['record_id']),None),'action':'linked_to_physical_contract_views' if matched else 'rejected_unproven_or_incomplete_candidate','canonical_anchors':[s['source_anchor'] for s in matched],'reason':'完整原文的同一实名合同方、独立转让表格及编号角色关联；附表/摘要复述不新增，旧错误及字段保留'})
    for e in source:
        trace.append({'record_id':e['record_id'],'transaction_anchor':e['source_anchor'],'origin':'source_program_v1612_not_raw_model','agreement_binding':e['agreement_binding']})
    source=[{k:v for k,v in e.items() if k not in ('source_anchor','agreement_binding')} for e in source]
    return {'scope_label':'目标公告','scope_reason':'完整原文的协议实名角色与成对交易表逐主体视图；汇总受让方只用明示合计，不按同值或姓名合并不同物理行','events':copy.deepcopy(source)},trace,dispositions
