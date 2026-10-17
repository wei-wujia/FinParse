"""Coordinate and grammatical proofs; no announcement IDs or business answers."""
import copy,re
from decimal import Decimal
from workspace import *
from pipeline.source_review import blocks,numeric
from pipeline.equity_sources import tables,identity_names,unique,HOLD
from pipeline.cell_evidence import covers,value_of
from pipeline.multitype_structure import norm
from pipeline.multitype import set_field,blank_event
from pipeline import equity_sources as eq,field_quality as q
from pipeline.model_protocol import check

OLD_CANDIDATES=eq.base_candidates
OLD_LITERAL=eq.base_literal_identity

def direct_trade_cells(event,field,doc):
    if field not in ('shares','price','change_ratio'):return []
    found=[];names=identity_names(event.get('subject_name'),doc)
    for local in tables(doc).values():
        trade=[h for h in local if re.fullmatch(r'(?:增持|减持|变动|转让)(?:股数|数量)\((?:万|亿)?股\)',norm(h['text']))]
        date=[h for h in local if re.fullmatch(r'(?:增持|减持|变动|转让)(?:时间|日期)',norm(h['text']))]
        if len(trade)!=1 or len(date)!=1:continue
        if ('增持' in trade[0]['text'] and event['event_type']=='减持') or ('减持' in trade[0]['text'] and event['event_type']=='增持'):continue
        for c in local:
            if not numeric(c) or not q.current(c,doc):continue
            y=(c['bbox'][1]+c['bbox'][3])/2
            owner=[b for b in local if norm(b['text']) in names and b['bbox'][1]<=y<=b['bbox'][3]]
            if len(owner)!=1:continue
            nh=[h for h in local if covers(h,owner[0]) and norm(h['text']) in ('姓名','股东名称','股东姓名')]
            if len(nh)!=1:continue
            hs=[h for h in local if covers(h,c)]
            selected=[h for h in hs if h==trade[0]] if field=='shares' else [h for h in hs if '价' in norm(h['text']) and '元/股' in norm(h['text'])] if field=='price' else [h for h in hs if re.fullmatch(r'占(?:公司)?总股本比例',norm(h['text']))]
            if len(selected)!=1:continue
            timing=[b for b in local if covers(date[0],b) and b['bbox'][1]<=y<=b['bbox'][3] and re.search(r'\d{4}年\d{1,2}月\d{1,2}日',norm(b['text']))]
            if len(timing)!=1:continue
            v=value_of(c,selected,field)
            if v is None:continue
            found.append({'value':v,'cell':c,'refs':unique([c]+selected+[owner[0]]+nh+[trade[0],date[0],timing[0]]+names[norm(owner[0]['text'])]),'relation':'named_actual_trade_row_with_timing_and_unit'})
    return found

def candidates(event,field,doc):
    result=OLD_CANDIDATES(event,field,doc)+direct_trade_cells(event,field,doc)
    # The same physical cell is one candidate, although old/new proof paths differ.
    return list({c.get('cell',{}).get('block_id') or tuple(b['block_id'] for b in c['refs']):c for c in result}.values())

def party_role(event,refs,doc):
    """Same contiguous named transfer clause proves a role, not adjacent wording."""
    role=event.get('subject_role');names=identity_names(event.get('subject_name'),doc)
    if role not in ('转让方','受让方'):return False
    for g in q.clause_groups(refs):
        t=norm(''.join(b['text'] for b in g))
        m=re.search(r'([^。；]{2,280})将其(?:合计)?持有[^。；]{0,110}?转让给([^。；]{2,100})',t)
        if not m:continue
        # An earlier agreement-signing preamble can mention the recipient;
        # only the immediate grammatical subject before 将其 is the sender.
        side=re.split('[，,]',m[1])[-1] if role=='转让方' else m[2]
        if any(n and n in side for n in names):return True
    return False

def literal(event,field,doc):
    if OLD_LITERAL(event,field,doc):return True
    bs=blocks(doc);refs=[bs[i] for i in event['evidence'][field]['block_ids'] if i in bs]
    return field=='subject_role' and party_role(event,refs,doc)

def install():
    return candidates,literal

def reference_repair(payload,doc,kind):
    out=copy.deepcopy(payload);changes=[]
    if out is None or kind!='equity':return out,changes
    bs=blocks(doc)
    def put(e,f,refs):
        before=copy.deepcopy(e['evidence'][f]);set_field(e,f,e[f],unique(refs))
        e['evidence'][f]['status']='v1429同值源关系修复；业务值未变'
        if before!=e['evidence'][f]:changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':copy.deepcopy(e['evidence'][f]),'value':e[f],'business_value_unchanged':True})
    for e in out['events']:
        for f in ('shares','price','change_ratio'):
            if e[f] is None:continue
            cs=[c for c in direct_trade_cells(e,f,doc) if c['value']==Decimal(str(e[f]))]
            if len(cs)==1:put(e,f,cs[0]['refs'])
        if e.get('subject_role') in ('转让方','受让方'):
            found=[]
            for page in doc['pages']:
                ls=[b for b in page['blocks'] if b['block_type']!='table_cell']
                for i in range(len(ls)):
                    for n in range(1,7):
                        refs=ls[i:i+n]
                        if len(refs)==n and party_role(e,refs,doc):found.append(refs)
            minimal=[r for r in found if not any({b['block_id'] for b in z}<{b['block_id'] for b in r} for z in found)]
            existing=set(e['evidence']['subject_role']['block_ids'])
            narrowed=[r for r in minimal if existing.intersection(b['block_id'] for b in r)]
            if narrowed:minimal=narrowed
            current_matter=[r for r in minimal if any('本次权益变动系' in norm(b['text']) for b in r)]
            if current_matter:minimal=current_matter
            if len(minimal)>1:
                # Several reference subsets may prove the same named clause.
                # This selects one physical occurrence, not a new business value.
                best=min((r[0]['page'],r[0]['bbox'][1],len(r)) for r in minimal)
                minimal=[r for r in minimal if (r[0]['page'],r[0]['bbox'][1],len(r))==best]
            # Repeated same explicit clause is chosen by existing source location;
            # ties do not prove a unique repair.
            if len(minimal)==1:put(e,'subject_role',minimal[0])
        if e.get('change_method')=='协议转让':
            refs=[bs[i] for i in e['evidence']['change_method']['block_ids'] if i in bs]
            for r in list(refs):
                if r['block_type']=='table_cell':continue
                ls=[b for b in next(p for p in doc['pages'] if p['page']==r['page'])['blocks'] if b['block_type']!='table_cell'];ix=ls.index(r)
                last=r
                for nxt in ls[ix+1:ix+3]:
                    if not 0<=nxt['bbox'][1]-last['bbox'][3]<=24:break
                    if re.match(r'^\d{4}年|^[一二三四五六七八九十]+[、.]',norm(nxt['text'])):break
                    refs.append(nxt);last=nxt
            if '协议转让' in norm(''.join(b['text'] for b in refs)):put(e,'change_method',refs)
            else:
                own=[bs[i] for i in e['evidence']['subject_role']['block_ids']]
                titles=[b for b in bs.values() if b['page']==1 and b['block_type']!='table_cell' and '协议转让' in norm(b['text']) and '完成过户' in norm(b['text'])]
                if len(titles)==1 and party_role(e,own,doc):put(e,'change_method',titles+own)
    return out,changes

def plan_rows(doc):
    """Only named physical rows below a single explicit plan money boundary."""
    out=[]
    for local in tables(doc).values():
        nh=[h for h in local if norm(h['text']) in ('姓名','股东名称')]
        ah=[h for h in local if re.fullmatch(r'拟(?:增持|减持)金额(?:下限|上限)\((?:万|亿)?元\)',norm(h['text']))]
        if len(nh)!=1 or len(ah)!=1:continue
        for c in local:
            if not numeric(c) or not covers(ah[0],c):continue
            y=(c['bbox'][1]+c['bbox'][3])/2
            owners=[b for b in local if covers(nh[0],b) and b['bbox'][1]<=y<=b['bbox'][3] and re.fullmatch(r'[\u4e00-\u9fff]{2,4}',norm(b['text'])) and norm(b['text']) not in ('合计','总计')]
            if len(owners)!=1:continue
            name=owners[0];v=value_of(c,[ah[0]],'amount')
            if v is not None:out.append({'anchor':c['block_id'],'subject':norm(name['text']),'refs':unique([c,ah[0],name,nh[0]]),'value':v,'bound':'lower_bound' if '下限' in ah[0]['text'] else 'upper_bound'})
    return out

def construct_plans(doc):
    rows=plan_rows(doc);bs=blocks(doc);events=[];trace=[];bounds=[]
    title=[b for b in bs.values() if b['page']==1 and b['block_type']!='table_cell' and re.search('增持.*计划.*公告',norm(b['text']))]
    if len(title)!=1 or not rows:return None,[],[]
    ls=[b for b in bs.values() if b['block_type']!='table_cell']
    date=[];method=[];currency=[]
    for i,b in enumerate(ls):
        if '增持计划实施的期限' in norm(b['text']):date=[x for x in ls[i:i+3] if x['page']==b['page']]
        if '拟增持方式' in norm(b['text']):method=[x for x in ls[i:i+2] if x['page']==b['page']]
        if '拟增持金额' in norm(b['text']) and '人民币' in norm(b['text']):currency=[x for x in ls[i:i+2] if x['page']==b['page']]
    for row in rows:
        e=blank_event('equity','source-plan-'+row['anchor'])
        set_field(e,'subject_name',row['subject'],row['refs'][2:]);set_field(e,'event_type','增持',title);set_field(e,'direction','增加',title);set_field(e,'event_status','拟发生',title)
        if method:set_field(e,'change_method','集中竞价、大宗交易',method)
        if date:set_field(e,'date_raw',''.join(b['text'] for b in date),date);set_field(e,'date_kind','条件日期',date)
        if currency:set_field(e,'currency','CNY',currency)
        cs=eq.identity_candidates(e,'subject_name',doc)
        roles=[]
        for local in tables(doc).values():
            for n in local:
                if norm(n['text'])!=row['subject']:continue
                for r in local:
                    if r.get('row')!=n['row'] or r==n:continue
                    hs=[h for h in local if covers(h,r) and norm(h['text'])=='职务']
                    if len(hs)==1:roles.append((norm(r['text']),[r,hs[0],n]))
        if roles and len({r[0] for r in roles})==1:
            owned=roles[0][1];n=owned[-1]
            nh=[h for h in bs.values() if h['block_type']=='table_cell' and covers(h,n) and norm(h['text'])=='姓名']
            set_field(e,'subject_role',roles[0][0],owned+nh)
        for f in ('holding_before','holding_ratio_before'):
            found=eq.table_candidates(e,f,doc)
            if len(found)==1:set_field(e,f,float(found[0]['value']),found[0]['refs'])
        reasons={'shares':'该主体仅披露拟增持金额下限，未披露确定交易股数；当前持股不能替代', 'shares_raw':'个人计划表仅列金额下限，未披露计划股数原文', 'amount':'个人拟增持金额下限不是确定成交金额；界限及原文另存planned_bounds', 'price':'计划明确不设价格区间，未披露确定成交价格', 'change_ratio':'没有该个人确定增持股数及变动比例，不使用当前持股比例', 'ratio_denominator':'没有个人当次变动比例，持股表总股本分母不作该空值依据', 'date_start':'披露日起相对期限并有窗口期及停牌顺延，没有确定开始交易日期', 'date_end':'相对六个月期限且停牌可能顺延，不能推算确定终止日期', 'holding_after':'计划尚未实施，未披露增持后持股数量', 'holding_ratio_after':'计划尚未实施，未披露增持后持股比例', 'counterparty':'拟通过公开市场等方式增持，未披露该个人具体交易对方'}
        for f,why in reasons.items():e['null_reasons'][f]=why
        bounds.append({'record_id':e['record_id'],'kind':row['bound'],'value':float(row['value']),'currency':'CNY','source_ids':[b['block_id'] for b in row['refs']],'quotes':[b['text'] for b in row['refs']]})
        events.append(e);trace.append({'record_id':e['record_id'],'transaction_anchor':row['anchor'],'origin':'AI_source_rule_plan_candidate_not_raw_model','physical_name_cell':row['refs'][2]['block_id']})
    return {'scope_label':'目标公告','scope_reason':'原文拟增持金额表逐人独立计划行；合计不创建事件，金额界限不当确定成交金额','events':events},trace,bounds
