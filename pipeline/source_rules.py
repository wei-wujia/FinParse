"""Generic source-only rule recovery. No review answers or announcement IDs.

Physical transactions, clause groups, explicit units and named ownership are
the only inputs. This is a separate program candidate, never a model score.
"""
from .source_text import norm,unique
import copy,re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from .multitype import blank_event,set_field
from .type_specs import fields
from .source_cache import source_lookup

VERSION='source-rules-1.6.16'
NUM=r'[\d,，]+(?:\.\d+)?'
DATE=r'(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})日?'
def value(raw,unit='',ratio=False):
    t=norm(raw);m=re.fullmatch('('+NUM+r')(%|％|万股|亿股|股|亿元|万元|元)?',t)
    if not m:return None
    n=Decimal(m[1].replace(',','').replace('，',''));u=m[2] or unit
    if ratio or '%' in u or '％' in u:n/=100
    elif '亿' in u:n*=100000000
    elif '万' in u:n*=10000
    return int(n) if n==n.to_integral_value() else float(n)
def dates(raw):
    vals=[]
    for m in re.finditer(DATE,norm(raw)):
        try:
            v=date(*map(int,m.groups())).isoformat()
            if m[1]!='9999' and v not in vals:vals.append(v)
        except ValueError:pass
    return vals
def put(e,f,v,bs,reason='唯一直接源证据'):
    if v is None:return
    refs=unique(bs)
    if not refs:return
    set_field(e,f,v,refs);e['evidence'][f]['status']='源规则候选：'+reason
def prose(doc):
    return [b for p in doc['pages'] for b in p['blocks'] if b['block_type']!='table_cell' and not re.fullmatch(r'\s*\d+\s*',b['text'])]
def title_refs(doc):
    from .document_scope import notice_title
    ls=prose(doc);b=notice_title(doc,ls)
    if not b:
        matches=[x for x in ls if x['page']==1 and x['bbox'][1]<doc['pages'][0]['height']*.4 and re.search('关于.*权益变动.*更正',norm(x['text']))]
        b=matches[0] if len(matches)==1 else None
    if not b:return '',[]
    refs=[b];first=[x for x in ls if x['page']==b['page']];ix=first.index(b)
    for nxt in first[ix+1:ix+3]:
        if '公告' in norm(''.join(x['text'] for x in refs)) or not 0<=nxt['bbox'][1]-refs[-1]['bbox'][3]<=24:break
        refs.append(nxt)
    return norm(''.join(x['text'] for x in refs)),refs
@source_lookup
def clauses(doc):
    # Reuse physical paragraph grouping; no concatenation across distant rows.
    from business_relations import sentences
    return sentences(doc)
def refs_for(c,a,z):return [b for start,end,b in c['positions'] if start<z and end>a]
def headers_for(doc,c):
    return [b for p in doc['pages'] for b in p['blocks'] if b['block_type']=='table_cell' and b['page']==c['page'] and b.get('table_index')==c.get('table_index') and b['row']<c['row'] and b['bbox'][0]-.5<=(c['bbox'][0]+c['bbox'][2])/2<=b['bbox'][2]+.5 and b['text'].strip()]
def timing(e,raw,refs,pledge=False,end=False):
    k='pledge_end_date' if end else 'pledge_start_date' if pledge else 'date'
    ds=dates(raw);conditional=bool(re.search('办理.*解除|解除.*日|之日起|顺延|待|届满|9999|日至.*?之日',norm(raw)))
    put(e,k+'_raw',norm(raw),refs)
    if pledge:
        kind='条件日期' if conditional else '确定日期' if len(ds)==1 else '多日期' if len(ds)>1 else '缺失'
        if '9999' in norm(raw):
            from .source_business import null
            null(e,k,'9999年为业务占位日期的可能性尚未核实；不得作为确定到期日')
            put(e,k+'_kind','无效日期',refs);return
        put(e,k+'_kind',kind,refs)
        if len(ds)==1 and not conditional:put(e,k,ds[0],refs)
    else:
        put(e,'date_kind','条件日期' if conditional else '确定日期' if len(ds)==1 else '区间' if len(ds)==2 else '多日期' if len(ds)>2 else '待复核',refs)
        if ds and not conditional:
            put(e,'date_start',ds[0],refs);put(e,'date_end',ds[-1],refs)

def pledge(doc,base):
    graph=doc.get('table_structure',{});bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']};events=[];inventory=[]
    for r in graph.get('transactions',[]):
        anchor=r['anchor'];matches=[e for e in base['events'] if anchor in e.get('evidence',{}).get('pledged_shares',{}).get('block_ids',[])]
        e=copy.deepcopy(matches[0]) if len(matches)==1 else blank_event('pledge','source-'+anchor)
        e['source_anchor']=anchor;e['record_id']='source-'+anchor
        for flag in ('is_extension','is_supplementary_pledge'):
            e[flag]=None;e['null_reasons'][flag]='本交易未形成明确的是/否证据；不能因未提及、解除或新增类型推定为否';e['evidence'].pop(flag,None)
        for f,cs in r['candidates'].items():
            if f not in fields('pledge') or len(cs)!=1 or f in ('event_type','is_extension','event_status','shareholder_role'):continue
            c=cs[0];data=unique([bs[i] for i in c.get('data_ids',[]) if i in bs]);refs=unique([bs[i] for i in c['block_ids'] if i in bs]);raw=''.join(b['text'] for b in data);unit=''.join(bs[i]['text'] for i in c.get('header_ids',[]) if i in bs)
            if not raw:continue
            if f in ('pledge_start_date','pledge_end_date'):timing(e,raw,refs,True,f=='pledge_end_date');continue
            if f.endswith('_raw') or f.endswith('_kind'):continue
            if f=='is_supplementary_pledge':
                if norm(raw) in ('是','否'):put(e,f,norm(raw)=='是',refs,c['method'])
            elif f.endswith('ratio'):put(e,f,value(raw,unit,True),refs,c['method'])
            elif f.endswith('shares'):put(e,f,value(raw,unit),refs,c['method'])
            else:put(e,f,norm(raw),refs,c['method'])
        if e.get('is_supplementary_pledge') is False and '补充质押' in norm(e.get('pledge_purpose')):
            before=copy.deepcopy(e['evidence'].get('is_supplementary_pledge',{}))
            e.setdefault('source_conflicts',[]).append({'field':'is_supplementary_pledge','table_no':before,'purpose':copy.deepcopy(e['evidence'].get('pledge_purpose',{})),'reason':'是/否列与本行用途表述冲突；不裁定true或false'})
            e['is_supplementary_pledge']=None;e['evidence'].pop('is_supplementary_pledge',None)
            e['null_reasons']['is_supplementary_pledge']='本行表格否与用途补充质押冲突；需更正或登记证明，不推定是/否'
        typec=r['candidates'].get('event_type',[])
        if len(typec)==1:
            c=typec[0];ids=c.get('header_ids',[])+c.get('section_ids',[]);refs=unique([bs[i] for i in ids if i in bs]);t=norm(''.join(b['text'] for b in refs))
            v='解除质押' if '解除质押' in t else '质押展期或延期购回' if re.search('延期|展期',t) else '补充质押' if e.get('is_supplementary_pledge') is True else '新增质押' if '质押' in t else None
            if v:
                put(e,'event_type',v,refs)
                if v=='质押展期或延期购回':put(e,'is_extension',True,refs)
                put(e,'event_status','已发生',refs)
        # The finest role requires a named literal clause, never a percentage.
        from .source_business import role_proofs,null
        roles=role_proofs(e.get('shareholder_name'),doc,'pledge')
        if roles:
            put(e,'shareholder_role',roles[0]['value'],roles[0]['refs'],'共享实名身份及定义证明；与表格审计采用同一来源')
        elif e.get('shareholder_role') is not None:
            null(e,'shareholder_role','未形成该股东实名身份的直接证明；不从比例或复合是/否列推定')
        events.append(e);inventory.append({'anchor':anchor,'source_ids':[anchor],'kind':'independent_transaction','page':r['page']})
    # Unrecognized existing events are preserved and explicitly not certified.
    existing_ids={x['anchor'] for x in inventory}
    historical_ids={x['anchor'] for x in graph.get('historical_transactions',[])}
    for e in base['events']:
        if re.fullmatch(r'(合计|总计|小计)[：:]?',norm(e.get('shareholder_name'))):continue
        ev=e.get('evidence',{}).get('pledged_shares',{})
        if historical_ids.intersection(ev.get('block_ids',[])):continue
        if existing_ids.intersection(ev.get('block_ids',[])):continue
        if graph.get('transactions'):events.append(copy.deepcopy(e))
    if not events:events=copy.deepcopy(base['events'])
    return {**base,'events':events,'scope_label':'目标公告' if events else base['scope_label']},inventory

def bid_inventory(doc):
    title,trefs=title_refs(doc);ls=prose(doc);items=[];text='';positions=[]
    for b in ls:
        # Running headers and disclosure footer are not transaction clauses.
        if re.search('证券代码|公告编号|证券简称',b['text']):continue
        start=len(text);text+=norm(b['text'])+'\n';positions.append((start,len(text),b))
    def refs(a,z):return unique([b for s,e,b in positions if s<z and e>a])
    # Explicit separately numbered notices. Avoid an introductory combined list.
    rx=r'(?:^|\n)(?:\d+[.、])?([^\n。]{2,180}?)被确定为本项目\s*([A-Z]+(?:-\d+)?)(?:标段)?中标人[。；].{0,12}?中\s*标价[：:]('+NUM+r')元'
    compact=text.replace('\n','')
    # Source positions with layout whitespace removed are retained separately.
    cp=[];cursor=0
    for s,z,b in positions:
        t=norm(b['text']);cp.append((cursor,cursor+len(t),b));cursor+=len(t)
    def crefs(a,z):return unique([b for s,e,b in cp if s<z and e>a])
    for m in re.finditer(r'(?:\d+[.、])?([\u4e00-\u9fffA-Za-z()“”]+(?:有限公司|联合体)(?:为牵头方的联合体|组成的联合体)?)被确定为本项目([A-Z]+-\d+)标段中标人。中标价[：:]('+NUM+r')元',compact):
        amount=float(Decimal(m[3].replace(',','')));rr=crefs(m.start(),m.end());aid=rr[0]['block_id']+':'+m[2]
        winner=m[1]
        if winner.startswith('联合方'):
            start=max(compact.rfind('。',0,m.start()),compact.rfind('；',0,m.start()))+1
            segment=compact[start:m.start()+len(m[1])]
            party_start=segment.find('子公司')
            if party_start>=0:segment=segment[party_start+3:]
            winner=segment;rr=unique(crefs(start,m.end()))
        items.append({'anchor':aid,'refs':rr,'project':m[2]+'标段','winner':winner,'amount':amount,'amount_raw':m[3]+'元','identifier':m[2],'scope':'标段金额','current':True})
    # Candidate procurement groups: one explicitly priced product/package group
    # is one event; several packages with one amount are never disaggregated.
    if re.search('预中标|候选',title) or re.search(r'推荐的中标候选人公示',compact):
        issuer=[b for b in ls[:6] if re.fullmatch(r'[\u4e00-\u9fffA-Za-z()]{3,70}股份有限公司',norm(b['text']))]
        subjects=list(re.finditer(r'(?:公司子公司([\u4e00-\u9fff]{2,35}有限公司)|公司)预计中标该项目',compact))
        # The issuer's defined 公司 reference may physically precede the verb.
        subjects+=list(re.finditer(r'(?:[“”"()以下简称]{1,20})公司[“”"()]{1,5}(?:及相关子公司)?预计中标该项目',compact))
        subjects.sort(key=lambda s:s.start())
        for m in re.finditer(r'([^。；，,]{1,100}?)\((?:分标编号[：:]([^)]{3,140})|(包\d+(?:、包\d+)*))\)金额约?('+NUM+r')(万元|亿元|元)',compact):
            before=[s for s in subjects if s.start()<m.start()+len(m[1])]
            if not before:continue
            s=before[-1];subsidiary=s[1] if s.lastindex else None;winner=subsidiary or (norm(issuer[0]['text']) if len(issuer)==1 else '公司')
            product=re.sub(r'^.*?该项目','',m[1]);rr=crefs(m.start(),m.end());winnerrefs=crefs(s.start(),s.end())+(issuer if not subsidiary else [])
            code=m[2] or m[3]
            packages=re.search(r'包\d+(?:、包?\d+)*',code)
            if packages:product+=packages[0]
            items.append({'anchor':rr[0]['block_id']+':'+code,'refs':unique(rr+winnerrefs),'project':product,'winner':winner,'amount':value(m[4],m[5]),'amount_raw':m[4]+m[5],'identifier':code,'scope':'标段金额','current':True,'approximate':True,'event_type':'候选中标'})
    return items

def bid(doc,base):
    title,trefs=title_refs(doc);items=bid_inventory(doc);events=[];inventory=[]
    if items:
        for r in items:
            e=blank_event('bid','source-'+r['anchor']);e['source_anchor']=r['anchor']
            for f,key in [('project_name','project'),('winning_entity','winner'),('amount','amount'),('amount_raw','amount_raw'),('project_identifier','identifier'),('amount_scope','scope')]:put(e,f,r.get(key),r['refs'])
            if r.get('approximate'):e['qualifiers']={'amount':'约数；独立产品/包组总金额，不能拆分给各包'}
            ty=r.get('event_type') or ('候选中标' if re.search('预中标|候选',title) else '正式中标');put(e,'event_type',ty,trefs+r['refs']);put(e,'event_status','候选' if ty=='候选中标' else '已中标',trefs+r['refs'])
            events.append(e);inventory.append({'anchor':r['anchor'],'source_ids':[b['block_id'] for b in r['refs']],'kind':'independent_priced_project','page':r['refs'][0]['page']})
    else:events=copy.deepcopy(base['events'])
    # Contract lot rows use the physically covered merged project cell. Amount
    # headers explicitly distinguish subsidiary amounts from contract totals.
    rows=defaultdict(list)
    for p in doc['pages']:
        for b in p['blocks']:
            if b['block_type']=='table_cell':rows[(b['page'],b['table_index'],b['row'])].append(b)
    lot_events=[]
    for cs in rows.values():
        if any(re.fullmatch(r'(合计|总计|小计)[：:]?',norm(b['text'])) for b in cs):continue
        local=[b for p in doc['pages'] for b in p['blocks'] if b['block_type']=='table_cell' and b['page']==cs[0]['page'] and b['table_index']==cs[0]['table_index']]
        graph=doc.get('multitype_structure',{});table_id=f"p{cs[0]['page']}:t{cs[0]['table_index']}"
        link=next((l for l in graph.get('links',[]) if l['table']==table_id),None)
        prior_headers=[b for p in doc['pages'] for b in p['blocks'] if link and b['block_id'] in link['header_ids']]
        hs=local+prior_headers
        wh=[b for b in hs if norm(b['text']) in ('中标子公司','中标公司','中标单位')];ph=[b for b in hs if norm(b['text'])=='项目名称'];lh=[b for b in hs if norm(b['text'])=='标段名称'];ah=[b for b in hs if re.fullmatch(r'(?:子公司合同金额|中标金额|合同金额)\((?:万|亿)?元\)',norm(b['text']))]
        if not (len(wh)==len(ph)==len(lh)==len(ah)==1):continue
        def owned(h):
            qq=[b for b in cs if b['column']==h['column'] and (b['page']!=h['page'] or b['row']>h['row'])]
            return qq[0] if len(qq)==1 else None
        winner,lot,amount=owned(wh[0]),owned(lh[0]),owned(ah[0])
        if not (winner and lot and amount and value(amount['text'],ah[0]['text']) is not None):continue
        mid=(lot['bbox'][1]+lot['bbox'][3])/2
        ps=[b for b in local if b['column']==ph[0]['column'] and b['row']>ph[0]['row'] and b['bbox'][1]<=mid<=b['bbox'][3] and b['text'].strip()]
        project_context=[]
        if not ps and link:
            open_cells=[b for b in local if b['column']==ph[0]['column'] and b.get('open_continuation_edge') and b['bbox'][1]<=mid<=b['bbox'][3]]
            if len(open_cells)==1:
                ids=open_cells[0]['provenance']['previous_column_ids']
                ps=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in ids and b['text'].strip() and b['block_id'] not in link['header_ids']]
                project_context=open_cells
        if len(ps)!=1:continue
        e=blank_event('bid','source-'+amount['block_id']);e['source_anchor']=amount['block_id']
        put(e,'project_name',norm(ps[0]['text'])+' '+norm(lot['text']),[ps[0],lot,ph[0],lh[0]]);put(e,'project_identifier',norm(lot['text']),[lot,lh[0]]);put(e,'winning_entity',norm(winner['text']),[winner,wh[0]])
        if project_context:e['cross_page_project_proof']={'relation':link,'empty_geometry':[b['provenance'] for b in project_context],'previous_name_source':ps[0]['block_id'],'not_blank_inference':True}
        if '子公司' in ah[0]['text']:
            put(e,'company_amount',value(amount['text'],ah[0]['text']),[amount,ah[0],winner]);put(e,'company_amount_raw',amount['text']+' '+ah[0]['text'],[amount,ah[0]])
            e['null_reasons']['amount']='本行只披露子公司合同份额；标段总额不能从公司份额推算'
        else:put(e,'amount',value(amount['text'],ah[0]['text']),[amount,ah[0]]);put(e,'amount_raw',amount['text']+' '+ah[0]['text'],[amount,ah[0]]);put(e,'amount_scope','标段金额',[amount,ah[0],lot])
        put(e,'event_type','合同签订' if '合同' in ah[0]['text'] else '正式中标',trefs+[ah[0]]);put(e,'event_status','已签约' if '合同' in ah[0]['text'] else '已中标',trefs+[ah[0]])
        if '出资' in title:e['temporal_scope']='历史合同背景；本次为投资出资'
        lot_events.append(e);inventory.append({'anchor':amount['block_id'],'source_ids':[amount['block_id']],'kind':'historical_contract_lot' if '出资' in title else 'independent_contract_lot','page':amount['page']})
    if lot_events:events=lot_events
    if not items and not lot_events:
        from business_relations import investment_scope
        focal=investment_scope(doc)
        if focal:
            for c in clauses(doc):
                m=re.search(r'\d{4}年\d{1,2}月\d{1,2}日[，,]?([^。；]{2,80}作为牵头方的联合体)被确定为([^。；]{2,80}项目)中标方',c['text'])
                if not m:continue
                e=blank_event('bid','source-historical-'+c['refs'][0]['block_id']);e['source_anchor']=c['refs'][0]['block_id'];put(e,'winning_entity',m[1],c['refs']);put(e,'project_name',m[2],c['refs']);put(e,'event_type','正式中标',c['refs']);put(e,'event_status','已中标',c['refs']);e['historical_award_date']=focal['historical_bid_date'];e['temporal_scope']='历史核心项目中标背景；本次事项为拟出资';e['current_matter']=focal['current_matter']
                e['null_reasons']['amount']='本次公告披露出资金额，未形成合同中标总额的确定值；不能将投资资本金作为中标金额'
                events=[e];inventory=[{'anchor':e['source_anchor'],'source_ids':[b['block_id'] for b in c['refs']],'kind':'historical_focal_award','page':c['refs'][0]['page']}];base={**base,'scope_reason':focal['reason']};break
    # A signed contract is one event even when the same announcement also
    # repeats its award. Read explicit label fields from the contract section.
    if len(events)==1 and not events[0].get('winning_entity') and re.search('签订.*合同|合同.*签订',title):
        e=events[0]
        for c in clauses(doc):
            t=c['text']
            for f,pattern in [('winning_entity',r'(?:承包人|承包方|乙方)[：:]([^。；]{2,130})'),('tenderer',r'(?:发包人|发包方|甲方)[：:]([^。；]{2,130})'),('project_name',r'(?:工程名称|项目名称)[：:]([^。；]{2,180})')]:
                m=re.search(pattern,t)
                if m and e.get(f) is None:
                    v=re.split(r'\d+[、.][^：:]{1,20}[：:]',m[1])[0]
                    put(e,f,v,c['refs'])
            m=re.search(r'(?:合同总金额|合同金额|合同价款)[：:]?(?:人民币)?('+NUM+r')(万元|亿元|元)',t)
            if m:put(e,'amount',value(m[1],m[2]),c['refs']);put(e,'amount_raw',m[1]+m[2],c['refs']);put(e,'amount_scope','合同金额',c['refs']);put(e,'event_type','合同签订',trefs+c['refs']);put(e,'event_status','已签约',trefs+c['refs'])
    # Page footer announcement date, explicit tenderer and duration clauses.
    ls=prose(doc);footer=[b for b in ls if re.fullmatch(DATE,norm(b['text']))];footerdate=dates(footer[-1]['text'])[0] if footer and dates(footer[-1]['text']) else None
    for e in events:
        if footerdate:put(e,'announcement_date',footerdate,[footer[-1]])
        for c in clauses(doc):
            t=c['text']
            m=re.search(r'招标单位([^。；]{2,60}?有限公司)(?:发出|为|[，。])',t)
            if m and not e.get('tenderer'):put(e,'tenderer',m[1],c['refs'])
            if re.search('尚未.*?(?:合同|通知书)|签署.*不确定',t) and not e.get('conditions_raw'):put(e,'conditions_raw',t,c['refs'])
        if e.get('source_anchor'):
            rs=[b for b in ls if b['block_id'] in e['evidence']['amount']['block_ids']]
            for r in list(rs):
                same=[b for b in ls if b['page']==r['page']];ix=same.index(r);rs+=same[ix+1:ix+3]
            t=norm(''.join(b['text'] for b in unique(rs)));m=re.search(r'工期[：:]([^。；]{1,40})',t)
            if m:put(e,'duration_raw',m[1],rs)
        # A company share only follows its explicitly named amount clause.
        for c in clauses(doc):
            if not e.get('winning_entity') or e['winning_entity'] not in c['text']:continue
            m=re.search(r'承担本标段总工程量的('+NUM+r')%.*?折合预期中标价约为('+NUM+r')元',c['text'])
            if m:
                put(e,'consortium_share_ratio',value(m[1],ratio=True),c['refs']);put(e,'company_amount',value(m[2]),c['refs']);put(e,'company_amount_raw',m[2]+'元',c['refs'])
    return {**base,'events':events,'scope_label':'目标公告' if events else base['scope_label']},inventory

def equity(doc,base):
    from .equity_sources import candidates,identity_candidates,table_candidates
    import business_relations as br
    from source_relations import construct_plans
    plan,ptrace,bounds=construct_plans(doc)
    events=copy.deepcopy(plan['events'] if plan else base['events']);inventory=[];title,trefs=title_refs(doc)
    # Standard disclosure form: each named information declarant is separate.
    # A single aggregate quantity for several declarants is not allocated.
    allbs=[b for p in doc['pages'] for b in p['blocks']];forms=defaultdict(list)
    for b in allbs:
        if b['block_type']=='table_cell':forms[(b['page'],b['table_index'])].append(b)
    form_events=[]
    for local in forms.values():
        keys=[b for b in local if re.fullmatch(r'信息披露义务人\d*',norm(b['text']))]
        owners=[]
        for k in keys:
            ns=[b for b in local if b['row']==k['row'] and b['column']>k['column'] and b['text'].strip()]
            if len(ns)==1:owners.append((k,ns[0]))
        if not owners:continue
        ts=[b for b in local if norm(b['text'])=='权益变动时间']
        ds=[b for b in local if ts and b['row']==ts[0]['row'] and b['column']>ts[0]['column'] and b['text'].strip()]
        heads=[b for b in local if re.fullmatch(r'(?:增持|减持|变动)(?:股数|数量)\((?:万|亿)?股\)',norm(b['text']))]
        ty='减持' if any('减持' in b['text'] for b in heads) else '增持' if any('增持' in b['text'] for b in heads) else None
        if ty is None:
            explicit=[c for c in clauses(doc) if re.search('本次权益变动属于(?:增持|减持)',c['text'])]
            if explicit:ty=re.search('本次权益变动属于(增持|减持)',explicit[0]['text'])[1]
        if not ty:continue
        for k,n in owners:
            e=blank_event('equity','source-form-'+n['block_id']);e['source_anchor']=n['block_id'];put(e,'subject_name',norm(n['text']),[n,k]);put(e,'event_type',ty,heads or explicit[0]['refs']);put(e,'direction','增加' if ty=='增持' else '减少',heads or explicit[0]['refs']);put(e,'event_status','进行中' if '进展' in title else '已发生',trefs or [n,k])
            if len(ds)==1:timing(e,ds[0]['text'],ds+ts)
            if len(owners)>1:
                e['null_reasons']['shares']='多个信息披露义务人仅披露本次合计股数，没有各主体分配；不从前后持股相减';e['null_reasons']['change_ratio']='仅披露多主体合计变动比例，未披露个人当次变动比例'
                e['unallocated_group_source_ids']=[b['block_id'] for b in local if heads and b['column']==heads[0]['column'] and b['row']>heads[0]['row']]
            form_events.append(e)
    if form_events and not plan:events=form_events
    if not events and '更正' in title:
        from .multitype_structure import section_at,temporal_at
        owners=[]
        for c in clauses(doc):
            m=re.search(r'公司股东([\u4e00-\u9fff]{2,4})(?:先生|女士)?保证',c['text'])
            if m:owners.append((m[1],c['refs']))
        names={n for n,_ in owners};current=[]
        for c in clauses(doc):
            b=c['refs'][0]
            if section_at(doc,b['page'],b['bbox'][1])!='更正后' or temporal_at(doc,b['page'],b['bbox'][1])=='historical_trade':continue
            m=re.search(r'(?:买入|卖出)上市公司('+NUM+r')股股份',c['text'])
            if m and '信息披露义务人' in c['text']:current.append((c,m))
        if len(names)==1 and len(current)==1:
            c,m=current[0];e=blank_event('equity','source-corrected-'+c['refs'][0]['block_id']);e['source_anchor']=c['refs'][0]['block_id'];name=next(iter(names));put(e,'subject_name',name,owners[0][1]);ty='增持' if '买入' in c['text'] else '减持';put(e,'event_type',ty,c['refs']);put(e,'direction','增加' if ty=='增持' else '减少',c['refs']);put(e,'event_status','已发生',c['refs']);put(e,'shares',value(m[1]),c['refs']);put(e,'shares_raw',m[1]+'股',c['refs']);timing(e,c['text'],c['refs'])
            rm=re.search(r'股份\(占本报告书签署之日上市公司股份总数的('+NUM+r')%\)',c['text'])
            if rm:put(e,'change_ratio',value(rm[1],ratio=True),c['refs']);put(e,'ratio_denominator','公司总股本',c['refs'])
            if '集中竞价交易方式' in c['text']:put(e,'change_method','集中竞价交易',c['refs'])
            events=[e]
    if plan:
        for tr in ptrace:
            next(e for e in events if e['record_id']==tr['record_id'])['source_anchor']=tr['transaction_anchor']
    # Two sides of a transfer are different subject events. A before/after
    # table is not itself evidence of a transfer, nor a source of differences.
    if '协议转让' in title:
        proofs=br.completed_transfer_proofs(doc);rows=defaultdict(list)
        for p in doc['pages']:
            for b in p['blocks']:
                if b['block_type']=='table_cell':rows[(b['page'],b['table_index'],b['row'])].append(b)
        selected=[]
        for cs in rows.values():
            for n in cs:
                name=norm(n['text'])
                if not name or re.search('合计|一致行动人|名称|持股|协议|比例|数量',name) or not re.search(r'[\u4e00-\u9fff]',name) or len(name)>45:continue
                role=None;rr=[]
                for c in clauses(doc):
                    t=c['text']
                    if name not in t:continue
                    if re.search(re.escape(name)+r'[^。；]{0,100}转让(?:给|其持有)',t):role='转让方';rr=c['refs']
                    if re.search(r'(?:向|转让给|受让方)'+r'[^。；]{0,30}'+re.escape(name),t):role='受让方';rr=c['refs']
                for r in proofs:
                    if name in r.get('text','') and not role:
                        role='受让方' if '转让给'+name in r['text'] else '转让方' if name in r['text'].split('转让给')[0] else None;rr=r['refs']
                if not role:continue
                e=blank_event('equity','source-party-'+n['block_id']);e['source_anchor']=n['block_id']
                put(e,'subject_name',name,[n]+rr);put(e,'subject_role',role,rr);put(e,'event_type','协议转让',trefs);put(e,'change_method','协议转让',trefs);put(e,'direction','转让' if role=='转让方' else '受让',rr)
                status='已完成' if '完成过户' in title else '拟发生' if any('尚需' in c['text'] or '拟通过协议转让' in c['text'] for c in clauses(doc)) else '待复核'
                put(e,'event_status',status,trefs+rr);selected.append(e)
        unique_subject={e['subject_name']:e for e in selected}
        if unique_subject:events=list(unique_subject.values())
    # Named monetary plan intervals in prose: retain distinct subjects while
    # leaving determinate amount and shares empty. No group allocation.
    if '计划' in title and not re.search('完成|届满|实施情况',title) and not plan:
        from .equity_sources import aliases,identity_names
        names={a['short']:re.sub(r'^.*?(?:的控股股东|公司控股股东|一致行动人)','',a['full']) for a in aliases(doc)};found={}
        for c in clauses(doc):
            for m in re.finditer(r'([\u4e00-\u9fff()]{2,35})本次增持金额不低于人民币('+NUM+r')(亿元|万元|元)',c['text']):
                name=m[1];name=names.get(name,name)
                if isinstance(name,list):continue
                e=blank_event('equity','source-plan-'+c['refs'][0]['block_id']+'-'+m[1]);rr=refs_for(c,m.start(),m.end())
                e['source_anchor']=rr[0]['block_id']
                definitions=identity_names(name,doc).get(norm(m[1]),[])
                put(e,'subject_name',name,rr+definitions);put(e,'event_type','增持',trefs);put(e,'direction','增加',trefs);put(e,'event_status','拟发生',trefs);put(e,'currency','CNY',rr)
                e['planned_bounds']={'lower':value(m[2],m[3]),'source_ids':[b['block_id'] for b in rr]};e['null_reasons']['amount']='只披露该主体计划金额界限，未披露确定成交金额；上下限单独保存';found[m[1]]=e
        if len(found)>1:events=list(found.values())
    for e in events:
        # A person label is not a legal subject name. Preserve the source quote
        # while cutting only an explicit 先生/女士 suffix, not arbitrary prose.
        if e.get('subject_name'):
            m=re.match(r'^([\u4e00-\u9fff]{2,4})(?:先生|女士)',norm(e['subject_name']))
            if m:
                rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence']['subject_name']['block_ids']];put(e,'subject_name',m[1],rr)
        if not e.get('subject_name'):
            role=r'(?:董事长|副董事长|董事|副总经理|总经理|副总裁|总裁|高级管理人员|股东)'
            proofs=[]
            for c in clauses(doc):
                m=re.search(role+r'(?:[、，]'+role+r')*([\u4e00-\u9fff]{2,4})(?:先生|女士)保证',c['text'])
                if m:proofs.append((m[1],c['refs']))
            if len({n for n,_ in proofs})==1 and proofs:put(e,'subject_name',proofs[0][0],proofs[0][1])
        # Rich candidate providers require explicit row/subject relation.
        for f in ('shares','price','change_ratio','amount','holding_before','holding_after','holding_ratio_before','holding_ratio_after'):
            if e.get(f) is not None:continue
            cs=candidates(e,f,doc)+br.completed_transfer_candidates(e,f,doc)
            # Physical proof uniqueness, not just the same numeric value.
            cs=list({tuple(b['block_id'] for b in unique(c['refs'])):c for c in cs}.values())
            vals={str(c['value']) for c in cs}
            if len(vals)==1 and cs:
                c=cs[0];v=c['value'];put(e,f,int(v) if Decimal(str(v))==Decimal(str(v)).to_integral_value() else float(v),c['refs'])
        # Dates are accepted only from this event's actual trade column.
        qs=e.get('evidence',{}).get('shares',{}).get('block_ids',[])
        for p in doc['pages']:
            for q in p['blocks']:
                if q['block_id'] not in qs or q['block_type']!='table_cell':continue
                local=[b for b in p['blocks'] if b['block_type']=='table_cell' and b['table_index']==q['table_index']]
                hs=[b for b in local if re.fullmatch(r'(?:增持|减持|变动|转让)(?:时间|日期|期间)',norm(b['text']))]
                same=[b for b in local if b['row']==q['row'] and any(h['column']==b['column'] for h in hs)]
                if len(same)==1:timing(e,same[0]['text'],[same[0]]+hs)
        if e.get('shares') is not None and not e.get('shares_raw'):
            rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence']['shares']['block_ids']];put(e,'shares_raw',' '.join(b['text'] for b in rr),rr)
        if e.get('change_ratio') is not None and not e.get('ratio_denominator'):
            rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence']['change_ratio']['block_ids']]
            if '总股本' in norm(''.join(b['text'] for b in rr)):put(e,'ratio_denominator','公司总股本',rr)
        for f in ('subject_role',):
            if e.get(f) is not None:continue
            names=__import__('pipeline.equity_sources',fromlist=['identity_names']).identity_names(e.get('subject_name'),doc);roles=[]
            from .cell_evidence import covers
            for local in forms.values():
                for n in local:
                    if norm(n['text']) not in names:continue
                    mid=(n['bbox'][1]+n['bbox'][3])/2
                    for r in local:
                        hs=[h for h in local if norm(h['text']) in ('职务','身份','股东身份') and covers(h,r)]
                        if hs and r['text'].strip() and r['row']>hs[0]['row'] and r['bbox'][1]<=mid<=r['bbox'][3]:roles.append((norm(r['text']),[r]+hs+[n]))
            if len({v for v,_ in roles})==1 and roles:put(e,f,roles[0][0],roles[0][1])
        if not e.get('direction') and e.get('event_type') in ('增持','减持'):
            refs=e['evidence']['event_type']['block_ids'];rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in refs];put(e,'direction','增加' if e['event_type']=='增持' else '减少',rr)
        if e.get('event_status')=='拟发生':
            for f in ('shares','amount','change_ratio'):
                refs=e.get('evidence',{}).get(f,{}).get('quotes',[]);t=norm(''.join(refs))
                if e.get(f) is not None and re.search('不超过|不低于|上限|下限|拟增持金额',t):
                    e.setdefault('planned_bounds',{})[f]={'value':e[f],'quotes':refs};e[f]=None;e['null_reasons'][f]='本行仅披露计划界限，不是确定成交值；界限已另存planned_bounds';e['evidence'][f]={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'计划界限与成交值分离'}
        if e.get('source_anchor'):inventory.append({'anchor':e['source_anchor'],'source_ids':[e['source_anchor']],'kind':'independent_subject','page':next((b['page'] for p in doc['pages'] for b in p['blocks'] if b['block_id']==e['source_anchor']),1)})
    from .release_source_program import apply
    result={**(plan or base),'events':events,'scope_label':'目标公告' if events else base['scope_label']};result,_=apply(result,doc,'equity')
    return result,inventory

def apply(doc,kind,base):
    from .source_disclosures import scope_proof
    proof=scope_proof(doc,kind)
    if proof:
        return {**base,'events':[],'scope_label':proof['scope_label'],'scope_reason':proof['scope_reason']},{'version':VERSION,'inventory':[],'source_only':True,'scope_proof':proof,'not_independent_accuracy':True,'original_event_count':len(base['events']),'candidate_event_count':0}
    from .semantic_sources import clean_rows,inventory as shared_inventory
    shared,shared_trace=clean_rows(doc,kind)
    if shared is not None:
        return shared,{'version':VERSION,'inventory':shared_inventory(doc,kind),'source_trace':shared_trace,'source_only':True,'not_independent_accuracy':True,'original_event_count':len(base['events']),'candidate_event_count':len(shared['events'])}
    if kind=='pledge':
        from .scope_proofs import subsidiary_pledge
        proof=subsidiary_pledge(doc)
        if proof:return {**base,'events':[],'scope_label':proof['scope_label'],'scope_reason':proof['scope_reason']},{'version':VERSION,'inventory':[],'source_only':True,'scope_proof':proof,'not_independent_accuracy':True,'original_event_count':len(base['events']),'candidate_event_count':0}
    from .source_business import direct_rows,recover
    rows=direct_rows(doc,kind) if kind in ('bid','equity') else []
    if rows:out,inventory=recover(base,doc,kind,rows)
    else:out,inventory={'pledge':pledge,'bid':bid,'equity':equity}[kind](doc,base)
    from .source_completion_pipeline import apply as complete_source
    out=complete_source(out,doc,kind)
    from .source_business import complete_fields
    out=complete_fields(out,doc,kind)
    from .business_program import apply as program
    out,program_changes,pending=program(out,doc,kind)
    trace=[{'record_id':e['record_id'],'transaction_anchor':e['source_anchor'],
            'holding_headers':{},'ratio_unit_refs':{}} for e in out['events'] if e.get('source_anchor')]
    if kind=='bid':
        from .bid_anchors import repair_trace
        trace,anchor_changes=repair_trace(out,trace,doc)
        program_changes+=anchor_changes
        anchors={t['record_id']:t['transaction_anchor'] for t in trace}
        for e in out['events']:
            if e['record_id'] in anchors:e['source_anchor']=anchors[e['record_id']]
    for e in out['events']:
        for f in fields(kind):
            if e.get(f) is None:e['null_reasons'][f]=e['null_reasons'].get(f) or '源规则未形成该独立事件本字段的唯一直接证据；不利用累计、邻行或总额推算'
            else:e['null_reasons'][f]=None
    return out,{'version':VERSION,'inventory':inventory,'source_trace':trace,'program_changes':program_changes,'pending':pending,'source_only':True,'not_independent_accuracy':True,'original_event_count':len(base['events']),'candidate_event_count':len(out['events'])}
