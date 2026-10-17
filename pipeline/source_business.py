"""Source-derived business recovery. No labels, notice IDs or API answers read.

Keep physical rows independent; a uniquely named contract can have two views,
but aggregate quantities are never apportioned or computed from holdings.
"""
from .source_text import norm, unique, blocks
import copy,re
from decimal import Decimal
from .multitype import blank_event,set_field
from .type_specs import fields
from .source_cache import source_lookup

VERSION='source-business-1.6.10-1'
NUM=r'\d[\d,，]*(?:\.\d+)?'

def sentences(doc):
    from .source_rules import clauses
    return clauses(doc)
def put(e,f,v,refs):
    if v is not None and refs:set_field(e,f,v,unique(refs));e['null_reasons'][f]=None
def null(e,f,reason):
    e[f]=None;e['null_reasons'][f]=reason
    e['evidence'][f]={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'源证据不足；不推断'}
def number(raw,unit='',ratio=False):
    from .source_rules import value
    return value(raw,unit,ratio)
def named(subject,doc):
    from .equity_sources import identity_names
    return identity_names(subject,doc)
def current(b,doc):
    from .field_quality import current as yes
    return yes(b,doc)

def role_proofs(subject,doc,kind=None):
    from .semantic_sources import roles
    proofs=roles(subject,doc)
    if kind!='pledge':return proofs
    from .common import SPEC
    allowed=SPEC['shareholder_roles']
    return [{**p,'value':p['value'] if p['value'] in allowed else '其他',
             'source_role':p['value']} for p in proofs]


def trade_candidates(e,f,doc):
    """Broader literal header spellings; same named physical row and units."""
    from .equity_sources import tables,row_name
    from .cell_evidence import covers,value_of
    out=[]
    for local in tables(doc).values():
        for c in local:
            if not current(c,doc) or not re.fullmatch(NUM+r'[%％]?',norm(c['text'])):continue
            heads=[h for h in local if covers(h,c)]
            ident=row_name(c,e,doc,local,local)
            # Disclosure forms and table headings use this name as well.
            if not ident:
                y=(c['bbox'][1]+c['bbox'][3])/2
                ns=named(e.get('subject_name'),doc)
                owners=[b for b in local if norm(b['text']) in ns and b['bbox'][1]<=y<=b['bbox'][3]]
                if len(owners)==1:
                    hs=[h for h in local if covers(h,owners[0]) and norm(h['text']) in ('信息披露义务人','交易主体')]
                    if len(hs)==1:ident=unique(owners+hs+ns[norm(owners[0]['text'])])
            if not ident:continue
            selected=[]
            if f=='shares':selected=[h for h in heads if re.fullmatch(r'(?:本次)?(?:增持|减持|变动)(?:公司)?(?:股票|股份)?(?:数量|股数)\((?:万|亿)?股\)',norm(h['text']))]
            elif f=='price':selected=[h for h in heads if re.search('成交均价|增持均价|减持均价',norm(h['text'])) and '元/股' in norm(h['text']) and '区间' not in h['text']]
            elif f=='change_ratio':
                selected=[h for h in heads if re.search(r'(?:增持|减持|变动)(?:数量)?占(?:公司)?总股本的?比例',norm(h['text']))]
            else:continue
            if len(selected)!=1:continue
            if selected[0].get('column')!=c.get('column') or (selected[0].get('colspan') or 1)!=1:continue
            if f=='shares' and not re.fullmatch(NUM,norm(c['text'])):continue
            # Actual share columns need no separate date column when the
            # header itself explicitly says 本次. Plans remain excluded.
            if re.search('计划|拟|上限|下限',norm(selected[0]['text'])):continue
            v=value_of(c,selected,f)
            if v is None:continue
            out.append({'value':v,'cell':c,'refs':unique([c]+selected+ident),'relation':'explicit_actual_trade_row'})
    return out

def numeric_candidates(e,f,doc):
    from .equity_sources import candidates
    from business_relations import completed_transfer_candidates
    from .semantic_sources import field_candidates
    cs=candidates(e,f,doc)+trade_candidates(e,f,doc)+completed_transfer_candidates(e,f,doc)+field_candidates(e,f,doc)
    if f in ('shares','change_ratio'):
        for src in prose_equity(doc):
            if norm(src['subject_name']) not in named(e.get('subject_name'),doc) or src.get(f) is None:continue
            if e.get('event_type') is not None and e['event_type']!=src['event_type']:continue
            refs=[blocks(doc)[i] for i in src['evidence'][f]['block_ids']]
            cs.append({'value':Decimal(str(src[f])),'refs':refs,'relation':'explicit_named_actual_prose',
                'source_anchor':src['source_anchor'],
                'raw':src.get('shares_raw') if f=='shares' else ''.join(b['text'] for b in refs),
                'denominator':src.get('ratio_denominator')})
    if f in ('shares','change_ratio','price','amount') and e.get('event_type')=='协议转让' and e.get('event_status')=='拟发生':
        for src in agreement_views(doc):
            if norm(src['subject_name']) not in named(e.get('subject_name'),doc) or src.get(f) is None:continue
            if e.get('subject_role')!=src.get('subject_role'):continue
            refs=[blocks(doc)[i] for i in src['evidence'][f]['block_ids']]
            cs.append({'value':Decimal(str(src[f])),'refs':refs,'relation':'explicit_named_agreement',
                'source_anchor':src['source_anchor'],'raw':src.get('shares_raw'),
                'denominator':src.get('ratio_denominator')})
    return list({(str(c['value']),tuple(sorted(b['block_id'] for b in c['refs']))):c for c in cs}.values())

def cited_role_proof(event,doc):
    """Accept explicit grammatical variants only with every source/alias ref."""
    from .agreement_sources import cited_role
    from .semantic_sources import cited_succession_role
    numbered=cited_role(event,doc) or cited_succession_role(event,doc)
    if numbered:return numbered
    cited=set(event.get('evidence',{}).get('subject_role',{}).get('block_ids',[]))
    for proof in role_proofs(event.get('subject_name'),doc):
        ids=[b['block_id'] for b in proof['refs']]
        if proof['value']==event.get('subject_role') and ids and set(ids)<=cited:return ids
    return None

def cited_transaction_ratio(event,doc,anchor=None):
    if event.get('change_ratio') is None or event.get('ratio_denominator')!='公司总股本':return None
    cited=set(event.get('evidence',{}).get('change_ratio',{}).get('block_ids',[]))
    for c in numeric_candidates(event,'change_ratio',doc):
        if c.get('relation') not in ('explicit_named_actual_prose','explicit_named_agreement','sole_named_receiver_of_explicit_completed_transfer'):continue
        if anchor and c.get('source_anchor') and c['source_anchor']!=anchor:continue
        if c.get('relation')=='explicit_named_actual_prose' and event.get('event_status') not in ('已发生','已完成'):continue
        ids=[b['block_id'] for b in c['refs']]
        if c['value']==Decimal(str(event['change_ratio'])) and set(ids)<=cited:return ids
    return None

@source_lookup
def actual_equity_rows(doc):
    from .equity_sources import tables
    from .cell_evidence import covers
    from .source_rules import timing
    out=[]
    title=norm(doc.get('document',{}).get('title',''))
    if '计划' in title and not re.search('实施|完成|进展|结果',title):return []
    for local in tables(doc).values():
        qh=[h for h in local if re.fullmatch(r'(?:本次)?(?:增持|减持|变动)(?:公司)?(?:股票|股份)?(?:数量|股数)\((?:万|亿)?股\)',norm(h['text']))]
        nh=[h for h in local if norm(h['text']) in ('姓名','股东名称','交易主体','信息披露义务人')]
        if len(qh)!=1 or len(nh)!=1:continue
        # A disclosure-form label names the value in its own row, not the
        # A/B share-kind cell of a later transaction subtable.
        if norm(nh[0]['text'])=='信息披露义务人' and nh[0]['row']!=qh[0]['row']:continue
        # A questionnaire label in the same column as its name label is not
        # a trade-table header. Nor is a merged header over unrelated numbers.
        if qh[0]['column']==nh[0]['column'] or (qh[0].get('colspan') or 1)!=1:continue
        for c in local:
            if not current(c,doc) or c['column']!=qh[0]['column'] or not covers(qh[0],c) or not re.fullmatch(NUM,norm(c['text'])):continue
            next_heads=[h for h in local if qh[0]['row']<h['row']<c['row'] and covers(h,c) and re.search(r'持有股份|持股数量|变动前|变动后|增持前|增持后',norm(h['text']))]
            if next_heads:continue
            y=(c['bbox'][1]+c['bbox'][3])/2
            owners=[b for b in local if b['column']==nh[0]['column'] and b['bbox'][1]<=y<=b['bbox'][3] and b['row']>nh[0]['row'] and b['text'].strip()]
            if len(owners)!=1 or re.search('合计|总计|小计',norm(owners[0]['text'])):continue
            n=owners[0];ns=named(norm(n['text']),doc);full=max(ns,key=len)
            e=blank_event('equity','source-row-'+c['block_id']);e['source_anchor']=c['block_id']
            put(e,'subject_name',full,[n,nh[0]]+ns[full]);typ='减持' if '减持' in qh[0]['text'] else '增持'
            for f,v in [('event_type',typ),('direction','减少' if typ=='减持' else '增加'),('event_status','已发生')]:put(e,f,v,[c,qh[0],n,nh[0]])
            put(e,'shares',number(c['text'],qh[0]['text']),[c,qh[0],n,nh[0]]);put(e,'shares_raw',c['text'],[c,qh[0],n,nh[0]])
            for f in ('price','change_ratio'):
                cs=trade_candidates(e,f,doc)
                cs=[z for z in cs if z['cell']['page']==c['page'] and z['cell']['table_index']==c['table_index'] and z['cell']['row']==c['row']]
                if len(cs)==1:
                    put(e,f,float(cs[0]['value']),cs[0]['refs'])
                    if f=='change_ratio':put(e,'ratio_denominator','公司总股本',cs[0]['refs'])
            dates=[h for h in local if re.fullmatch(r'(?:增持|减持|变动|交易)(?:时间|日期|期间)',norm(h['text']))]
            dc=[b for b in local if b['row']==c['row'] and any(covers(h,b) for h in dates)]
            if len(dc)==1:timing(e,dc[0]['text'],dc+dates+[n,nh[0]])
            methods=[h for h in local if re.fullmatch(r'(?:增持|减持|变动|交易)方式',norm(h['text']))]
            mc=[b for b in local if b['row']==c['row'] and any(covers(h,b) for h in methods) and b['text'].strip()]
            if len(mc)==1:put(e,'change_method',norm(mc[0]['text']),mc+methods+[n,nh[0]])
            out.append(e)
    return out

@source_lookup
def prose_equity(doc):
    """Explicit actual named aggregate, not cumulative holdings or old plan."""
    from .equity_sources import aliases
    from .source_rules import timing
    out=[];definitions=aliases(doc)
    for c in sentences(doc):
        t=c['text']
        if not all(current(b,doc) for b in c['refs']):continue
        m=re.search(r'([\u4e00-\u9fff()]{2,40})通过[^。；]{0,35}(集中竞价(?:交易)?|大宗交易)方式合计(增持|减持)(?:公司)?股份('+NUM+r')股',t)
        if not m or re.search(r'不超过|不低于',t):continue
        raw=m[1];defs=[a for a in definitions if raw.endswith(a['short'])]
        if len(defs)!=1:continue
        a=defs[0];e=blank_event('equity','source-prose-'+c['refs'][0]['block_id']);e['source_anchor']=c['refs'][0]['block_id']
        rr=unique(c['refs']+a['refs']);put(e,'subject_name',a['full'],rr)
        for f,v in [('event_type',m[3]),('direction','增加' if m[3]=='增持' else '减少'),('change_method',m[2]),('event_status','已完成' if '实施完毕' in t else '已发生'),('shares',number(m[4])),('shares_raw',m[4]+'股')]:put(e,f,v,rr)
        rm=re.search(r'占公司总股本[^。；]{0,110}的('+NUM+r')%',t)
        if rm:put(e,'change_ratio',number(rm[1],ratio=True),rr);put(e,'ratio_denominator','公司总股本',rr)
        # A date may be in the immediately preceding sentence, in the same
        # continuous paragraph. Never take a signing or disclosure date.
        date_refs=c['refs']
        page=doc['pages'][date_refs[0]['page']-1]
        ls=[b for b in page['blocks'] if b['block_type']!='table_cell'];ix=ls.index(date_refs[0])
        if ix and 0<=date_refs[0]['bbox'][1]-ls[ix-1]['bbox'][3]<=24:date_refs=unique([ls[ix-1]]+date_refs)
        text=norm(''.join(b['text'] for b in date_refs))
        dm=re.search(r'\d{4}年\d{1,2}月\d{1,2}日至\d{4}年\d{1,2}月\d{1,2}日(?:期间)?',text)
        if dm:timing(e,dm[0],date_refs)
        out.append(e)
    return out

@source_lookup
def agreement_views(doc):
    from .agreement_sources import views
    numbered=views(doc)
    if numbered:return numbered
    from .source_binding import contract_parties,planned_transfer
    parties=contract_parties(doc)
    if not parties:return []
    cs=sentences(doc);pending=[c for c in cs if re.search('本次协议转让尚需|本次股份转让实施条件获全部满足',c['text'])]
    if not pending:return []
    out=[]
    for own in parties:
        e=blank_event('equity','source-party-'+own['refs'][0]['block_id']);e['source_anchor']=own['refs'][0]['block_id']
        for f,v in [('subject_name',own['name']),('subject_role',own['role']),('event_type','协议转让'),('change_method','协议转让'),('direction','转让' if own['role']=='转让方' else '受让')]:put(e,f,v,own['refs'])
        put(e,'event_status','拟发生',own['refs']+pending[0]['refs']);out.append(e)
    planned_transfer({'events':out},doc)
    return out

def award_clauses(doc):
    """Explicit named subsidiary, project, lot and award price in one clause."""
    out=[]
    for c in sentences(doc):
        t=c['text']
        m=re.search(r'子公司([^。；]{3,60}?(?:有限责任公司|有限公司))\(以下简称“[^”]+”\)中标([^。；]{4,140}?)\(以下简称“[^”]+”(?:或“[^”]+”)?\)([A-Z]+-\d+)标段，中标金额('+NUM+r')(元|万元|亿元)',t)
        if not m:continue
        e=blank_event('bid','source-award-'+c['refs'][0]['block_id']);e['source_anchor']=c['refs'][0]['block_id']
        for f,v in [('winning_entity',m[1]),('project_name',m[2]+' '+m[3]+'标段'),('project_identifier',m[3]),('event_type','正式中标'),('event_status','已中标'),('amount',number(m[4],m[5])),('amount_raw',m[4]+m[5]),('amount_scope','标段金额')]:put(e,f,v,c['refs'])
        e['temporal_scope']='核心项目中标披露；本次拟投资另存，不作新中标'
        for z in sentences(doc):
            tm=re.search(r'本项目招标人([^。；]{3,60}?(?:有限责任公司|有限公司))\(以下简称',z['text'])
            if tm:put(e,'tenderer',tm[1],z['refs'])
            dm=re.search(r'项目计划工期(\d+个月)',z['text'])
            if dm:put(e,'duration_raw',dm[1],z['refs'])
        out.append(e)
    return out

def drug_rows(doc):
    from .equity_sources import tables,aliases
    from .cell_evidence import covers
    companies=[a for a in aliases(doc) if a['short']=='公司']
    if len({a['full'] for a in companies})!=1:return []
    a=companies[0];out=[];cs=sentences(doc)
    scope=[c for c in cs if '公司' in c['text'] and '拟中选本次集中采购' in c['text']]
    if len(scope)!=1:return []
    for local in tables(doc).values():
        hs=[h for h in local if norm(h['text']) in ('药品通用名称','药品通用名')]
        if len(hs)!=1:continue
        for n in local:
            if not covers(hs[0],n) or not n['text'].strip():continue
            e=blank_event('bid','source-product-'+n['block_id']);e['source_anchor']=n['block_id'];rr=scope[0]['refs']+a['refs']+[n,hs[0]]
            for f,v in [('project_name','全国药品集中采购：'+norm(n['text'])),('winning_entity',a['full']),('event_type','候选中标'),('event_status','候选')]:put(e,f,v,rr)
            for h in local:
                if norm(h['text'])!='采购周期':continue
                vals=[b for b in local if b['row']==n['row'] and covers(h,b) and b['text'].strip()]
                if len(vals)==1:put(e,'duration_raw',norm(vals[0]['text']),[vals[0],h,n,hs[0]])
            for f in ('amount','company_amount'):
                e['null_reasons'][f]='原表仅披露拟中选单价与片数，未披露合同总价；包装单位不同，不能相乘计算金额'
            out.append(e)
    return out

def complete_fields(payload,doc,kind):
    from .source_rules import timing
    for e in payload['events']:
        if kind=='equity':
            for f in ('shares','price','change_ratio','holding_before','holding_after','holding_ratio_before','holding_ratio_after','amount'):
                if e.get(f) is not None:continue
                cs=numeric_candidates(e,f,doc)
                if len({str(c['value']) for c in cs})==1 and cs:
                    c=min(cs,key=lambda z:len(z['refs']));put(e,f,float(c['value']),c['refs'])
                    if f=='change_ratio' and '总股本' in norm(''.join(b['text'] for b in c['refs'])):put(e,'ratio_denominator','公司总股本',c['refs'])
            # A named current completed clause can supply the shared actual
            # execution method/date, not its aggregate numerical quantity.
            ns=named(e.get('subject_name'),doc)
            for c in sentences(doc):
                if not any(n and n in c['text'] for n in ns) or not all(current(b,doc) for b in c['refs']):continue
                if re.search('拟|不超过|计划上限',c['text']):continue
                mm=re.search(r'(集中竞价(?:交易)?|大宗交易)(?:方式)?(?:增持|减持)',c['text'])
                if mm and e.get('change_method') is None:put(e,'change_method',mm[1],c['refs'])
                dm=re.search(r'于(\d{4}年\d{1,2}月\d{1,2}日)通过[^。；]{0,35}(?:增持|减持)(?:公司)?股份',c['text'])
                if dm and e.get('event_status') in ('已发生','已完成'):
                    from .source_rules import refs_for,dates
                    # Keep the named actual execution span. A later plan
                    # paragraph may share its layout group, but is not proof
                    # of this transaction's date.
                    own=[m for n in ns if n for m in re.finditer(re.escape(n),c['text'][:dm.start()])]
                    if not own:continue
                    rr=refs_for(c,min(m.start() for m in own),dm.end())
                    day=dates(dm[1])[0]
                    if e.get('date_raw') is None:timing(e,dm[1],rr)
                    for f in ('date_start','date_end'):
                        if e.get(f)==day:put(e,f,day,rr)
            rs=role_proofs(e.get('subject_name'),doc)
            if rs and e.get('subject_role') not in ('转让方','受让方'):put(e,'subject_role',rs[0]['value'],rs[0]['refs'])
        for f in fields(kind):
            if e.get(f) is None:
                if f not in e['evidence']:null(e,f,'本事件尚无唯一直接源证据，不从邻行、持股差额或投资额推算')
                e['null_reasons'][f]=e['null_reasons'].get(f) or '本事件原文未形成唯一直接源证据，不借其他主体或合计值'
            else:e['null_reasons'][f]=None
    return payload

def direct_rows(doc,kind):
    from .semantic_sources import direct_rows as shared
    rows=shared(doc,kind)
    if rows:return rows
    if kind=='equity':return agreement_views(doc) or actual_equity_rows(doc) or prose_equity(doc)
    if kind=='bid':return award_clauses(doc) or drug_rows(doc)
    return []

def recover(payload,doc,kind,rows=None):
    out=copy.deepcopy(payload);inventory=[]
    if rows is None:rows=direct_rows(doc,kind)
    if kind=='equity':
        if rows:
            out.update(events=copy.deepcopy(rows),scope_label='目标公告',scope_reason='本公告明确当事人条款或独立实际交易行；历史计划、持股合计和无变化行不新增事件')
    elif kind=='bid':
        if rows:out.update(events=copy.deepcopy(rows),scope_label='目标公告',scope_reason='原文明示独立中标项目/产品与主体；投资额、历史营收和候选条件分开保留')
    out=complete_fields(out,doc,kind)
    for e in out['events']:
        if e.get('source_anchor'):inventory.append({'anchor':e['source_anchor'],'semantic_key':e.get('source_semantic_key'),'source_ids':[e['source_anchor']],'page':blocks(doc)[e['source_anchor']]['page'],'kind':'direct_source_business'})
    return out,inventory
