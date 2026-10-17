"""Training-developed, source-only bindings. No review files or notice IDs."""
import re
from .source_rules import norm,put,value,prose,unique,clauses
from .equity_sources import identity_names

VERSION='source-binding-1.6.8'
NUM=r'\d[\d,，]*(?:\.\d+)?'

def identity_conflicts(event,doc):
    from .equity_sources import aliases
    name=norm(event.get('subject_name') or '')
    return [{'form_name':name,'prose_name':a['full'],'source_ids':[b['block_id'] for b in a['refs']],'reason':'正文全称与表单全称括号位置不同；不视为已确认同一法律主体'} for a in aliases(doc) if name and norm(a['full'])!=name and re.sub('[()]','',norm(a['full']))==re.sub('[()]','',name)]

def contract_parties(doc):
    labels={}
    for b in prose(doc):
        m=re.fullmatch(r'(甲方|乙方)/(转让方|受让方)[：:]([^。；]{2,70})',norm(b['text']))
        if m:labels.setdefault(m[1],[]).append({'name':m[3],'role':m[2],'refs':[b]})
    if set(labels)!={'甲方','乙方'} or any(len(v)!=1 for v in labels.values()):return None
    a,z=labels['甲方'][0],labels['乙方'][0]
    return (a,z) if a['role']=='转让方' and z['role']=='受让方' else None

def planned_transfer(payload,doc):
    parties=contract_parties(doc)
    if not parties:return payload
    a,z=parties;cs=clauses(doc);proof=a['refs']+z['refs']
    quantities=[];prices=[];amounts=[];windows=[]
    for c in cs:
        t=c['text']
        m=re.search(r'甲方[^。；]{0,35}向乙方转让其持有的上市公司('+NUM+r')股股份\(占上市公司总股本('+NUM+r')%\)',t)
        if m:quantities.append((m,c['refs']))
        m=re.search(r'本次股份转让的交易对价总额为('+NUM+r')元，相应标的股份单价为('+NUM+r')元/股',t)
        if m:amounts.append((m,c['refs']));prices.append((m,c['refs']))
        if re.search(r'本次股份转让实施条件获全部满足的[一二三四五六七八九十\d]+个交易日内.*过户登记至乙方',t):windows.append(c)
    if len(quantities)!=1:return payload
    m,rr=quantities[0]
    for e in payload['events']:
        if e.get('event_type')!='协议转让' or e.get('event_status')!='拟发生':continue
        ns=identity_names(e.get('subject_name'),doc)
        matched=[p for p in parties if p['name'] in ns]
        if len(matched)!=1:continue
        own=matched[0];other=z if own is a else a
        refs=unique(proof+rr+[b for defs in ns.values() for b in defs])
        if e.get('subject_role')!=own['role']:continue
        for f,v in [('shares',value(m[1])),('shares_raw',m[1]+'股'),('change_ratio',value(m[2],ratio=True)),('ratio_denominator','公司总股本')]:
            if e.get(f) is None:put(e,f,v,refs,'唯一合同甲乙方与明确约定转让数量；不是持股差额')
        put(e,'counterparty',other['name'],proof,'唯一协议甲乙方明示对应')
        e.setdefault('qualifiers',{}).update(shares='协议约定的确定股数，尚未完成过户；不代表已发生',change_ratio='协议约定比例；非累计持股比例')
        if len(amounts)==1:
            am,ar=amounts[0]
            for f,v in [('amount',value(am[1])),('price',value(am[2]))]:
                if e.get(f) is None:put(e,f,v,ar+proof,'唯一协议总对价及每股价格；不是分期付款')
            e['qualifiers']['amount']='同一协议总对价，转让和受让两侧重复展示，禁止跨事件相加'
        # Currency needs the literal 人民币 and this same agreed total, never
        # merely 元/股 or an unrelated partial payment clause.
        if e.get('amount') is not None and e.get('currency') is None:
            for c in cs:
                mm=re.search(r'次股份转让的交易对价总额为人民币('+NUM+r')元',c['text'])
                if mm and value(mm[1])==e['amount']:put(e,'currency','CNY',c['refs']+proof,'同一协议总对价明确人民币')
        if len(windows)==1 and e.get('date_raw') is None:
            w=windows[0];put(e,'date_raw',w['text'],w['refs']+proof);put(e,'date_kind','条件日期',w['refs']+proof)
            for f in ('date_start','date_end'):
                e[f]=None;e['null_reasons'][f]='过户以实施条件全部满足为前提，未披露确定日历端点；协议签署日不是过户日'
        e['contract_party_binding']={'version':VERSION,'source_ids':[b['block_id'] for b in refs],'parties':[a['name'],z['name']],'agreed_not_executed':True,'duplicate_sides_not_additive':True}
        identities=[]
        for c in cs:
            for role in ('控股股东','董事、总裁'):
                if any(n and re.search(re.escape(role)+re.escape(n)+r'(?:先生|女士|\(|[，,。；]|$)',c['text']) for n in ns):
                    identities.append({'value':role,'source_ids':[b['block_id'] for b in c['refs']],'quotes':[b['text'] for b in c['refs']],'page':sorted({b['page'] for b in c['refs']})})
        if identities:e['additional_identities']=identities
    return payload

def project_sections(doc,names):
    """Numbered exact project heading; stop at every new section/project."""
    sections=[];current=None
    for b in prose(doc):
        t=norm(b['text']);m=re.fullmatch(r'\d+[.．、]('+ '|'.join(re.escape(n) for n in sorted(names,key=len,reverse=True))+r')',t) if names else None
        if m:
            current={'project':m[1],'refs':[b]};sections.append(current);continue
        if re.match(r'^(?:[一二三四五六七八九十]+[、.．]|\([一二三四五六七八九十]+\)|\d+[.．、])',t):current=None
        if current:current['refs'].append(b)
    return sections

def bid(payload,doc):
    es=payload['events'];names={norm(e.get('project_name') or '').split('施工')[0] for e in es};names.discard('')
    sections=project_sections(doc,names)
    for e in es:
        pname=norm(e.get('project_name') or '').split('施工')[0]
        proof=[]
        for section in sections:
            if section['project']!=pname:continue
            text=''.join(norm(b['text']) for b in section['refs'])
            ms=list(re.finditer(r'(?:计划施工工期|建设工期|计划工期|施工工期)[：:]?\d+(?:\.\d+)?(?:个月|日历天|天)',text))
            for m in ms:proof.append((m[0],section['refs']))
        if proof and len({v for v,_ in proof})==1 and e.get('duration_raw') is None:
            v,rr=proof[0];put(e,'duration_raw',v,rr,'唯一具名项目概述内工期；缺陷责任期另项不混入')
        if e.get('company_amount') is not None and e.get('amount') is None:
            for f in ('amount','amount_raw','amount_scope'):
                e['null_reasons'][f]='原表明确列为子公司合同金额，仅能确定公司份额；未披露可唯一适用于本标段的合同总额，不将子公司份额推为标段总额'
        # An enumerated co-winner cell does not prove the legal consortium.
        if not e.get('consortium_members') and re.search('[、，,]',e.get('winning_entity') or ''):
            e['null_reasons']['consortium_members']='同格列出多个中标子公司，但未明确这些主体组成联合体；共同列名不等于联合体成员证明'
    return payload

def apply(payload,doc,kind):
    if kind=='bid':return bid(payload,doc)
    if kind!='equity':return payload
    planned_transfer(payload,doc)
    for e in payload['events']:
        # Same letters with brackets moved is a conflict diagnostic only.
        # It never creates an alias or supplies holdings from another name.
        conflicts=identity_conflicts(e,doc)
        if conflicts:
            e['source_identity_conflicts']=conflicts
            for f in ('subject_role','holding_before','holding_after','holding_ratio_before','holding_ratio_after','shares','change_ratio','change_method'):
                if e.get(f) is None:e['null_reasons'][f]='正文与表单主体全称不一致，缺少明确同一主体证据；不从相似名称或持股差额补值'
        if e.get('change_method') is None and e.get('event_status') in ('进行中','已发生','已完成'):
            ns=identity_names(e.get('subject_name'),doc);candidates=[]
            for c in clauses(doc):
                t=c['text']
                if '合计增持' not in t or not any(n and n in t for n in ns):continue
                if re.search('计划|不超过|不低于',t):continue
                m=re.search(r'以(集中竞价交易|大宗交易)方式合计增持',t)
                if m:candidates.append((m[1],c['refs']+[b for defs in ns.values() for b in defs]))
            if candidates and len({v for v,_ in candidates})==1:put(e,'change_method',candidates[0][0],candidates[0][1],'具名多主体实际增持方式可共享，合计数量不可分配')
    return payload
