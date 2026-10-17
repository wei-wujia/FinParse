"""Source-only context binding. No IDs, labels or historical answers as input."""
import re
from .source_rules import norm,put,prose,clauses,unique,value,dates
from .equity_sources import identity_names,aliases

VERSION='source-context-1.6.9'
from .semantic_sources import ROLE_ORDER

def role_candidates(event,doc):
    from .semantic_sources import roles
    return roles(event.get('subject_name'),doc)


def labelled_section(doc,pattern,max_lines=8):
    ls=prose(doc);found=[]
    for i,b in enumerate(ls):
        if not re.search(pattern,norm(b['text'])):continue
        rr=[b]
        for nxt in ls[i+1:i+max_lines]:
            t=norm(nxt['text'])
            if re.match(r'^(?:\(?[一二三四五六七八九十]+\)?[、.]|\([一二三四五六七八九十]+\)|\d+[、.])',t):break
            if nxt['page']>rr[-1]['page']+1:break
            if nxt['page']!=rr[-1]['page'] and rr[-1]['bbox'][3]<doc['pages'][rr[-1]['page']-1]['height']*.75:break
            rr.append(nxt)
            if re.search('[。；]$',t) and norm(''.join(z['text'] for z in rr)).count('(')<=norm(''.join(z['text'] for z in rr)).count(')'):break
        found.append(rr)
    return found

def bind_plan(payload,doc):
    events=payload['events']
    if not events or not all(e.get('event_status')=='拟发生' and e.get('event_type') in ('增持','减持') for e in events):return
    terms=labelled_section(doc,r'(?:计划的实施期限|计划实施的期限|减持期间|增持期限)[：:]')
    # One plan in this document, explicitly named plan participants. A holding
    # row alone does not make someone a participant in a shared plan.
    group_ids=set()
    for rr in labelled_section(doc,r'(?:增持主体[：:]|计划增持主体|\d+[、.]增持主体$)'):
        group_ids.update(b['block_id'] for b in rr)
    for e in events:
        names=identity_names(e.get('subject_name'),doc)
        ownerrefs=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in group_ids and any(n and n in norm(b['text']) for n in names)]
        if len(events)==1:ownerrefs=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence'].get('subject_name',{}).get('block_ids',[])]
        if ownerrefs and len(terms)==1:
            rr=unique(terms[0]+ownerrefs);t=norm(''.join(b['text'] for b in terms[0]));put(e,'date_raw',t,rr,'唯一具名计划的完整实施期限；保留跨页例外')
            put(e,'date_kind','条件日期',rr)
            for f in ('date_start','date_end'):
                e[f]=None;e['null_reasons'][f]='计划窗口含相对起算、顺延或禁止交易例外，不是实际成交起止日；完整条款保留date_raw'
                e['evidence'][f]={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'计划日期与实际交易分离'}
            ds=dates(t)
            if len(ds)==2:e['planned_window']={'start':ds[0],'end':ds[1],'qualifiers':t,'source_ids':[b['block_id'] for b in rr],'not_actual_execution_dates':True}
        # Explicit RMB introduction adjacent to the individual amount table.
        # No numerical allocation or amount guessing occurs here.
        if not e.get('currency') and ownerrefs:
            anchors=[b for p in doc['pages'] for b in p['blocks'] if b['block_id']==e.get('source_anchor')]
            for a in anchors:
                if a['block_type']!='table_cell':continue
                local=[b for b in doc['pages'][a['page']-1]['blocks'] if b['block_type']=='table_cell' and b['table_index']==a['table_index']]
                if not any('拟增持金额' in norm(b['text']) for b in local):continue
                top=min(b['bbox'][1] for b in local)
                lead=[b for b in prose(doc) if b['page']==a['page'] and 0<top-b['bbox'][3]<40]
                if lead and '人民币' in norm(''.join(b['text'] for b in lead)):
                    put(e,'currency','CNY',lead+[a],'个人计划表紧邻人民币引导句；不将金额下限改为成交值')

def bid_context(payload,doc):
    cs=clauses(doc);ls=prose(doc)
    for e in payload['events']:
        # Explicit legal company alias definitions can expand the winner; the
        # original wording and all defining blocks remain in the proof.
        winner=norm(e.get('winning_entity'));rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence'].get('winning_entity',{}).get('block_ids',[])]
        for a in aliases(doc):
            if a['short'] in ('公司','本公司','上市公司') or norm(a['short']) not in winner:continue
            if '作为牵头方的联合体' in winner:
                winner=winner.replace(norm(a['short']),norm(a['full']));rr+=a['refs']
        if winner and winner!=norm(e.get('winning_entity')):put(e,'winning_entity',winner,rr,'原文明示简称定义')
        if len(payload['events'])==1:
            for c in cs:
                t=c['text']
                if not e.get('tenderer'):
                    m=re.search(r'招标人([^《，,。；]{3,65}?)(?:发布|发来|发出)',t)
                    if m:put(e,'tenderer',m[1],c['refs'],'明确招标人标签，不能将平台当作招标人')
                # A same-project literal definition adds context to a lot,
                # never unrelated historical lot numbers.
                ident=e.get('project_identifier')
                m=re.search(r'被确定为([^。；]{5,100}?)\(以下简称“本项目”\)',t)
                if m and ident and re.fullmatch(r'[A-Z]+-\d+',ident):put(e,'project_name',m[1]+' '+ident+'标段',c['refs']+rr,'本项目定义与独立标段关联')
                if e.get('event_type')=='合同签订':
                    m=re.search(r'(本合同经[^。；]{5,100}(?:生效|成立)[^。；]*[。；])',t)
                    if m:put(e,'conditions_raw',m[1],c['refs'],'本合同生效条款；不混用其他交易审批')
        if e.get('temporal_scope','').startswith('历史核心项目'):
            # Full EOD project title and consortium were disclosed before the
            # historical award. Do not import the subsequent investment table.
            for c in cs:
                t=c['text']
                m=re.search(r'公开选聘(.+?)\(以下简称“[^”]+”(?:或“本项目”)?\)中标方',t)
                if m:put(e,'project_name',m[1],c['refs'],'历史核心项目唯一明示全称')
                if '牵头组建联合体共同参与投标，成员方为' in t:
                    lead=re.search(r'子公司([^，。；]{4,60}有限公司)\(以下简称“[^”]+”\)牵头组建',t)
                    tail=t.split('成员方为',1)[1]
                    tail=re.sub(r'\(以下简称“[^”]+”\)','',tail)
                    tail=tail.split('。')[0].replace('及公司子公司','、')
                    members=re.findall(r'[\u4e00-\u9fff()]{3,70}?(?:有限责任公司|有限公司)',tail)
                    members=[re.sub(r'^.*?(?:、|成员方为)','',x) for x in members]
                    if lead and members:put(e,'consortium_members','；'.join([lead[1]]+members),c['refs'],'同一项目具名牵头方及完整成员方列表')
                if '公司子公司中标工程建安费' in t and '中标设计费' in t:
                    m=re.search(r'公司子公司中标工程建安费[^。；]+',t)
                    if m:
                        put(e,'company_amount_raw',m[0],c['refs'],'两个独立费用分项保留原文，不加总成单一金额')
                        put(e,'amount_scope','公司份额',c['refs'])
                        e['null_reasons']['company_amount']='公司子公司建安费与设计费分别披露；未明示单一公司金额，不相加或分摊'
                        e['null_reasons']['amount_raw']='此处是公司费用分项，非中标总额；分项原文另存company_amount_raw'
                m=re.search(r'(本项目合作期限为[^。；]+)',t)
                if m:put(e,'duration_raw',m[1],c['refs'],'同一历史核心项目的合作期；不是另行投资主体存续期')
                if '本次出资' in t and '尚需' in t:
                    e.setdefault('context_matters',[]).append({'kind':'本次投资事项条件，非历史中标条件','text':t,'source_ids':[b['block_id'] for b in c['refs']]})
                    e['null_reasons']['conditions_raw']='审核条件属于本次拟出资事项，不是历史已中标事件的生效条件；另存context_matters'
        if '联合体' in (e.get('winning_entity') or '') and e.get('amount_scope')=='标段金额':
            e.setdefault('amount_qualifiers',{})['recipient']='本标段联合体中标总价；非单个公司施工份额'
        # Preserve a procurement-wide title/code as context without replacing
        # the independent priced product/package anchor.
        identifiers=e.get('project_identifier') or ''
        for c in cs:
            t=c['text'];m=re.search(r'“([^”]+?中标候选人公示)”\(招标编号[：:]([A-Z0-9-]+)\)',t)
            if not m or not any(i in t for i in (identifiers,norm(e.get('project_name'))) if i):continue
            e['procurement_context']={'name':m[1].removesuffix('中标候选人公示'),'tender_number':m[2],'source_ids':[b['block_id'] for b in c['refs']],'package_identifier':identifiers}
            if len(payload['events'])==1:
                put(e,'project_name',e['procurement_context']['name']+'：'+norm(e['project_name']),c['refs']+[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence']['project_name']['block_ids']],'采购项目全称与本包关联')

def apply(payload,doc,kind):
    if kind=='bid':bid_context(payload,doc)
    if kind=='equity':
        bind_plan(payload,doc)
        for e in payload['events']:
            rs=role_candidates(e,doc)
            if e.get('subject_role')=='受让方':
                names=identity_names(e.get('subject_name'),doc)
                for c in clauses(doc):
                    if any(n and re.search(r'公司控股股东变更为'+re.escape(n)+r'(?=[，,。；]|$)',c['text']) for n in names):
                        e.setdefault('additional_identities',[]).append({'value':'控股股东（过户后）','source_ids':[b['block_id'] for b in c['refs']],'quotes':[b['text'] for b in c['refs']],'page':sorted({b['page'] for b in c['refs']}),'qualifier':'过户完成后的身份；主字段仍保留受让方'})
            if rs and not e.get('source_identity_conflicts'):
                best=min(rs,key=lambda r:ROLE_ORDER.index(r['value']))
                if e.get('subject_role') not in ('转让方','受让方'):
                    put(e,'subject_role',best['value'],best['refs'],'冻结身份优先级及明确实名从句')
            if e.get('change_ratio') is not None and not e.get('ratio_denominator'):
                rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence']['change_ratio']['block_ids']]
                if re.search('公司股份总数|公司总股本',norm(''.join(b['text'] for b in rr))):put(e,'ratio_denominator','公司总股本',rr,'当次比例原文明确分母；不借持股表')
    return payload
