"""Source-only completion from named clauses; never reads review labels."""
from .source_text import norm
import re
from decimal import Decimal

VERSION='source-completion-1.6.7'
NUM=r'\d[\d,，]*(?:\.\d+)?'


def named_clauses(event,doc):
    from .equity_sources import identity_names
    from .source_rules import clauses
    ns=identity_names(event.get('subject_name'),doc)
    for c in clauses(doc):
        for n,definition in ns.items():
            if n and n in c['text']:
                yield n,c,list({b['block_id']:b for b in c['refs']+definition}.values())

def explicit_candidates(event,field,doc):
    """Only explicitly named executions. Cumulative *holdings* never supply trades."""
    from .source_rules import value
    out=[]
    for name,c,refs in named_clauses(event,doc):
        text=c['text'];start=text.find(name);t=text[start:]
        # Stop at another sentence; permit an actual completed-plan summary,
        # but exclude all bounds, forecasts and old plan description.
        t=re.split('[。；]',t)[0]
        if event.get('event_status')=='拟发生' and field in ('holding_before','holding_ratio_before'):
            # The first mention may only identify the person. Find the
            # explicitly named holdings clause anywhere in this source clause.
            m=re.search(re.escape(name)+r'直接持有公司('+NUM+r')股(?:A股)?股份[，,]约占公司总股本(?:的)?('+NUM+r'[%％])',text)
            if m:
                raw=m[1] if field=='holding_before' else m[2]
                out.append({'value':Decimal(str(value(raw,ratio='ratio' in field))),'refs':refs,'relation':'named_current_holdings_before_plan'})
            continue
        actual=bool(re.search(r'(?:累计)?(?:增持|减持)(?:公司)?(?:股票|股份)'+NUM+r'(?:万|亿)?股',t))
        if re.search('拟|不超过|不低于|上限|下限|计划自|计划在',t):continue
        if not actual:continue
        patterns={
            'shares':r'(?:累计)?(?:增持|减持)(?:公司)?(?:股票|股份)('+NUM+r'(?:万|亿)?股)',
            'change_ratio':r'占(?:目前)?(?:公司|本公司)?总股本(?:比例)?(?:为|的)?('+NUM+r'[%％])',
            'amount':r'(?:成交金额|成交金額|增持金额|减持金额)(?:为)?(?:人民币)?('+NUM+r'(?:万|亿)?元)'}
        if field not in patterns:continue
        ms=list(re.finditer(patterns[field],t))
        if len(ms)==1:
            v=value(ms[0][1],ratio=field=='change_ratio')
            if v is not None:out.append({'value':Decimal(str(v)),'refs':refs,'relation':'explicit_named_actual_execution','clause':t})
    return out

def role_proven(event,doc,text):
    """Role-owner adjacency with explicit punctuation; no role inheritance."""
    from .equity_sources import identity_names
    role=norm(event.get('subject_role'));text=norm(text)
    if not role:return False
    for name in identity_names(event.get('subject_name'),doc):
        if not name:continue
        before=re.escape(role)+r'(?:的)?'+re.escape(name)+r'(?:先生|女士)?'
        after=re.escape(name)+r'(?:先生|女士)?[，,](?:系|为|是)?(?:公司)?'+re.escape(role)+r'(?=[，,。；]|$)'
        if re.search(before,text) or re.search(after,text):return True
    return False

def form_candidates(event,field,doc):
    """Single declarant + direct A-share trade row + named process clause.
    Multiple declarants, totals and missing source links are rejected.
    """
    if field not in ('shares','change_ratio'):return []
    from .equity_sources import tables,identity_names
    from .cell_evidence import covers,value_of
    from .source_rules import value
    ns=identity_names(event.get('subject_name'),doc);out=[]
    for local in tables(doc).values():
        labels=[b for b in local if re.fullmatch(r'信息披露义务人\d*',norm(b['text']))]
        if len(labels)!=1:continue
        owner=[b for b in local if b['row']==labels[0]['row'] and b['column']>labels[0]['column'] and b['text'].strip()]
        if len(owner)!=1 or norm(owner[0]['text']) not in ns:continue
        process=[b for b in local if b['text'].strip() and any(n and n in norm(b['text']) for n in ns) and re.search(r'(?:增持|减持)公司股份[\d,]+股',norm(b['text']))]
        if len(process)!=1:continue
        pt=norm(process[0]['text']);pm=re.search(r'(?:增持|减持)公司股份('+NUM+r'股)',pt) if field=='shares' else re.search(r'占公司总股本比例(?:为|的)?('+NUM+r'[%％])',pt)
        if not pm:continue
        expected=value(pm[1],ratio=field=='change_ratio')
        hs=[h for h in local if re.fullmatch(r'(?:增持|减持|变动)(?:股数|数量)\((?:万|亿)?股\)',norm(h['text']))] if field=='shares' else [h for h in local if re.fullmatch(r'(?:增持|减持|变动)比例\([%％]\)',norm(h['text']))]
        if len(hs)!=1:continue
        for cell in local:
            if not covers(hs[0],cell):continue
            row=[b for b in local if b['row']==cell['row']]
            if any(re.search('合计|总计|小计',norm(b['text'])) for b in row):continue
            if not any(re.fullmatch(r'A股|人民币普通股(?:\(A股\))?',norm(b['text'])) for b in row):continue
            v=value_of(cell,hs,field)
            if v is None or v!=Decimal(str(expected)):continue
            defs=[b for n,refs in ns.items() if n and n in pt for b in refs]
            refs=list({b['block_id']:b for b in [cell]+hs+owner+labels+process+defs}.values())
            out.append({'value':v,'cell':cell,'refs':refs,'relation':'single_declarant_named_process_and_direct_trade_row'})
    return out

def equity(payload,doc):
    from .source_rules import put,prose,timing,dates,value
    from .equity_sources import candidates,identity_names
    ls=prose(doc)
    # Shared plan terms are applicable only to an explicitly named group in
    # this plan. Historical plan summaries cannot supply actual trade fields.
    plan_group=bool(payload['events']) and all(e.get('event_status')=='拟发生' and e.get('event_type') in ('增持','减持') for e in payload['events'])
    shared=[]
    if plan_group:
        for j,b in enumerate(ls):
            t=norm(b['text']);field='date_raw' if re.search(r'计划的实施期限[：:]|增持期限[：:]',t) else 'change_method' if re.search(r'增持股份的方式和种类[：:]',t) else None
            if not field:continue
            rr=[b]
            for nxt in ls[j+1:j+5]:
                if nxt['page']!=b['page'] or re.match(r'^\([一二三四五六七八九十]+\)',norm(nxt['text'])):break
                rr.append(nxt)
            shared.append((field,rr))
    for e in payload['events']:
        ns=identity_names(e.get('subject_name'),doc)
        if plan_group:
            owners=[c for n,c,rr in named_clauses(e,doc) if re.search(r'增持主体[：:]',c['text'])]
            if len(owners)==1:
                for f,rr in shared:
                    if e.get(f) is not None:continue
                    proof=rr+owners[0]['refs'];t=' '.join(b['text'] for b in rr)
                    if f=='date_raw':timing(e,t,proof)
                    else:put(e,f,norm(t).split('：',1)[-1].split(':',1)[-1],proof)
        roles=[]
        for n,c,rr in named_clauses(e,doc):
            for role in ('职工代表董事','董事、副总经理','持股5%以上股东','控股股东','控股股东一致行动人','董事'):
                probe={**e,'subject_role':role}
                if role_proven(probe,doc,c['text']):roles.append((role,rr))
        # Most specific direct literal phrase wins; never infer a 5% role
        # from numerical holdings or a generic title alone.
        if not e.get('subject_role') and roles:
            longest=max(len(r) for r,_ in roles);best=[x for x in roles if len(x[0])==longest]
            if len({x[0] for x in best})==1:put(e,'subject_role',best[0][0],best[0][1],'实名身份从句')
        for n,c,rr in named_clauses(e,doc):
            t=c['text'];suffix=t[t.find(n):];suffix=re.split('[。；]',suffix)[0]
            # Subject-specific execution or plan method, not another named
            # party's method later in the paragraph.
            m=re.search(re.escape(n)+r'(?:先生|女士)?[^。；]{0,90}?(集中竞价(?:交易)?|大宗交易|协议转让)[^。；]{0,15}?(?:增持|减持|转让|的方式)',suffix)
            if m and not e.get('change_method'):put(e,'change_method',m[1],rr,'实名交易方式')
        for f in ('shares','amount','change_ratio','holding_before','holding_after','holding_ratio_before','holding_ratio_after','price'):
            if e.get(f) is not None or e.get('event_status')=='拟发生' and f in ('shares','amount','change_ratio','price'):continue
            cs=candidates(e,f,doc)
            if cs and len({c['value'] for c in cs})==1:put(e,f,float(cs[0]['value']) if cs[0]['value']%1 else int(cs[0]['value']),cs[0]['refs'],'实名数据及明确单位')
        if e.get('shares') is not None and not e.get('shares_raw'):
            ev=e['evidence']['shares'];rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in ev['block_ids']]
            put(e,'shares_raw',' '.join(b['text'] for b in rr),rr)
        if e.get('change_ratio') is not None and not e.get('ratio_denominator'):
            ev=e['evidence']['change_ratio'];rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in ev['block_ids']]
            if '总股本' in norm(''.join(b['text'] for b in rr)):put(e,'ratio_denominator','公司总股本',rr)
        if e.get('amount') is not None and not e.get('currency'):
            rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence']['amount']['block_ids']]
            if '人民币' in ''.join(b['text'] for b in rr):put(e,'currency','CNY',rr)
        if e.get('event_status')=='拟发生' and len(payload['events'])==1:
            # A single named plan may have labelled plan bounds and a relative
            # window. Keep bounds/raw text separate from executed numbers.
            for b in ls:
                t=norm(b['text'])
                if re.search(r'减持数量及比例[：:]',t):
                    m=re.search(r'不超过('+NUM+r'(?:万|亿)?股)',t)
                    if m:
                        put(e,'shares_raw',m[0],[b]);e.setdefault('planned_bounds',{})['shares_upper']={'value':value(m[1]),'source_ids':[b['block_id']]}
                if re.search(r'(?:减持|增持)方式[：:]',t) and not e.get('change_method'):
                    m=re.search(r'(?:减持|增持)方式[：:]([^。；]+)',t)
                    if m:put(e,'change_method',m[1],[b])
                if re.search(r'(?:减持|增持)期间[：:]',t) and not e.get('date_raw'):
                    ix=ls.index(b);rr=[b]
                    for nxt in ls[ix+1:ix+3]:
                        if nxt['page']!=b['page'] or nxt['bbox'][1]-rr[-1]['bbox'][3]>24:break
                        rr.append(nxt)
                        if '）' in nxt['text'] or '）。' in nxt['text']:break
                    if norm(''.join(x['text'] for x in rr)).count('(')>norm(''.join(x['text'] for x in rr)).count(')'):
                        nextpage=[x for x in ls if x['page']==b['page']+1]
                        if nextpage and norm(nextpage[0]['text']).startswith('期间除外'):
                            rr.append(nextpage[0])
                    timing(e,' '.join(x['text'] for x in rr),rr)
            if e.get('holding_before') is None:
                for n,c,rr in named_clauses(e,doc):
                    m=re.search(re.escape(n)+r'(?:先生|女士)?持有公司股份('+NUM+r'(?:万|亿)?股)[，,]占公司总股本(?:比例)?('+NUM+r'[%％])',c['text'])
                    if m:put(e,'holding_before',value(m[1]),rr);put(e,'holding_ratio_before',value(m[2],ratio=True),rr)
        if not e.get('date_raw') and e.get('event_status') in ('已完成','已发生'):
            for n,c,rr in named_clauses(e,doc):
                m=re.search(r'截至(\d{4}年\d{1,2}月\d{1,2}日)[，,]'+re.escape(n),c['text'])
                if m and '累计增持' in c['text']:
                    put(e,'date_raw','截至'+m[1],rr);put(e,'date_kind','待复核',rr)
                    for f in ('date_start','date_end'):
                        if e.get(f) is None:e['null_reasons'][f]='仅披露累计实施统计截止日，未披露实际交易区间端点；不将截止日当作成交日'
    return payload

def completed_transfers(payload,doc):
    """Repair full named transfer proof, not before/after differences."""
    import business_relations as br
    from .source_rules import put,timing
    from .equity_sources import identity_names
    proofs=br.completed_transfer_proofs(doc)
    if len({(p['value'],p['date']) for p in proofs})!=1:return payload
    for e in payload['events']:
        if e.get('event_type')!='协议转让' or e.get('event_status')!='已完成':continue
        clauses=[s for s in br.sentences(doc) if br.party_role(e,s['refs'],doc)]
        if not clauses:continue
        proof=min(clauses,key=lambda s:(s['refs'][0]['page'],s['refs'][0]['bbox'][1]))
        put(e,'subject_role',e['subject_role'],proof['refs'],'明确转让方与唯一受让方的完整从句，不继承截断引文')
        for f in ('shares','change_ratio'):
            if e.get(f) is not None:continue
            cs=br.completed_transfer_candidates(e,f,doc)
            if cs and len({c['value'] for c in cs})==1:
                c=cs[0];put(e,f,int(c['value']) if c['value']%1==0 else float(c['value']),c['refs'],c['relation'])
                if f=='shares':put(e,'shares_raw',c['raw'],c['refs'])
                if f=='change_ratio':put(e,'ratio_denominator',c['denominator'],c['refs'])
        if not e.get('date_raw'):
            source=norm(''.join(b['text'] for b in proofs[0]['refs']))
            m=re.search(r'已于(\d{4}年\d{1,2}月\d{1,2}日完成过户登记)',source)
            if m:timing(e,m[1],proofs[0]['refs']+proof['refs'])
        # All named counterparties must occur on the opposite side of the
        # literal transfer predicate; ownership tables do not prove pairing.
        m=re.search(r'([^。；]+)将其(?:合计)?持有[^。；]+?转让给([^。；]+)',proof['text'])
        if m and not e.get('counterparty'):
            side=m[2] if e['subject_role']=='转让方' else m[1]
            others=[z for z in payload['events'] if z is not e and z.get('subject_role')!=e['subject_role'] and any(n and n in side for n in identity_names(z.get('subject_name'),doc))]
            if others:
                names=[];defs=[]
                for z in others:
                    ns=identity_names(z['subject_name'],doc);full=max(ns,key=len);names.append(full);defs+=ns[full]
                put(e,'counterparty','；'.join(names),proof['refs']+defs,'同一明确转让从句的相反交易方；不从持股表猜配对')
    return payload

def chinese_date(text):
    from datetime import date
    t=norm(text);m=re.fullmatch(r'([〇○零一二三四五六七八九]{4})年([一二三四五六七八九十]{1,3})月([一二三四五六七八九十]{1,3})日',t)
    if not m:return None
    ds={c:i for i,c in enumerate('零一二三四五六七八九')};ds.update({'〇':0,'○':0})
    def number(s):
        if '十' in s:
            a,b=s.split('十');return (ds[a] if a else 1)*10+(ds[b] if b else 0)
        return ds[s]
    try:return date(int(''.join(str(ds[x]) for x in m[1])),number(m[2]),number(m[3])).isoformat()
    except (ValueError,KeyError):return None

def bid(payload,doc):
    from .source_rules import put,prose,clauses,value
    from .equity_sources import aliases
    ls=prose(doc);cs=clauses(doc)
    for e in payload['events']:
        if not e.get('announcement_date'):
            final_page=[b for b in ls if b['page']==doc['pages'][-1]['page']]
            footer=[b for j,b in enumerate(final_page) if chinese_date(b['text']) and
                    (b['bbox'][1]>doc['pages'][-1]['height']*.6 or
                     any(re.search('董事会|董事局',norm(x['text'])) for x in final_page[max(0,j-2):j]))]
            if len(footer)==1:put(e,'announcement_date',chinese_date(footer[0]['text']),footer,'中文落款日期按字面转换')
        winner=e.get('winning_entity') or ''
        if '牵头方' in winner and not winner.startswith('牵头方') and '分别收到' in winner:
            winner=winner[winner.index('牵头方'):];rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence']['winning_entity']['block_ids']];put(e,'winning_entity',winner,rr,'裁去收件背景，保留明确联合体主语')
        identifier=e.get('project_identifier')
        note=re.search(r'【注(\d+)】',winner)
        if note:
            for b in ls:
                if not re.match(r'注'+note[1]+r'[：:]',norm(b['text'])):continue
                ix=ls.index(b);rr=[b]
                for nxt in ls[ix+1:ix+5]:
                    if nxt['page']!=b['page'] or re.match(r'^(?:\d+[.、]|[一二三四五六七八九十]+[、])',norm(nxt['text'])):break
                    rr.append(nxt)
                t=norm(''.join(x['text'] for x in rr))
                project=norm(e.get('project_name') or '').split('施工')[0]
                if project and project not in t:continue
                m=re.search(r'为(.+?)联合体中标',t)
                if m:put(e,'consortium_members',m[1].replace('与','；'),rr,'表中注号与项目、标段一致的独立注释')
                m=re.search(r'(?:该标段合同金额总计|施工[一二三四五六七八九十]+标段合同总金额)('+NUM+r')元',t)
                if m:
                    put(e,'amount',value(m[1]),rr);put(e,'amount_raw',m[1]+'元',rr);put(e,'amount_scope','联合体总额',rr)
        for c in cs:
            t=c['text']
            if identifier and re.fullmatch(r'[A-Z]+-\d+',identifier):
                m=re.search(r'分别被确定为([^。；]{4,100}?)\(以下简称“本项目”\)',t)
                if m:put(e,'project_name',m[1]+' '+identifier+'标段',c['refs']+[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence']['project_identifier']['block_ids']])
            if len(payload['events'])==1:
                m=re.search(r'(?:PPP)?合作期[：:]([^。；]{1,80})',t)
                if m and not e.get('duration_raw'):put(e,'duration_raw',m[1],c['refs'])
                m=re.search(r'合同签订和合同条款尚存在不确定性[^。]+。',t)
                if m and not e.get('conditions_raw'):put(e,'conditions_raw',m[0],c['refs'])
            if '联合体' in winner:
                # Named members only. An unnamed consortium participant is
                # an explicit completeness limitation, never a made-up name.
                names=re.findall(r'(?:牵头方|联合方)?([\u4e00-\u9fff]{3,45}?(?:有限公司|有限责任公司))',winner)
                names=[re.sub(r'^.*?(?:牵头方|联合方|(?:本)?公司控股子公司)','',n) for n in names]
                if not names:
                    for a in aliases(doc):
                        # A generic issuer alias in "本公司控股子公司...所属
                        # 联合体" identifies ownership, not consortium membership.
                        if a['short'] in ('本公司','公司','上市公司'):continue
                        if a['short'] in winner:
                            names.append(re.sub(r'^(?:本)?公司控股子公司','',a['full']))
                if names and not e.get('consortium_members'):
                    rr=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in e['evidence']['winning_entity']['block_ids']]
                    defs=[b for a in aliases(doc) if a['full'] in names for b in a['refs']]
                    put(e,'consortium_members','；'.join(dict.fromkeys(names)),rr+defs,'只保留明确列名成员；未列名成员不补造')
                    e.setdefault('qualifiers',{})['consortium_members']='原文所列成员，不保证名单完整'
                for n in names:
                    m=re.search(re.escape(n)+r'承担本标段总工程量的('+NUM+r')%[，,]折合预期中标价约为('+NUM+r')元',t)
                    if m:
                        put(e,'consortium_share_ratio',value(m[1],ratio=True),c['refs']);put(e,'company_amount',value(m[2]),c['refs']);put(e,'company_amount_raw',m[2]+'元',c['refs']);e.setdefault('qualifiers',{})['company_amount']='预期约数，不表示已结算收入'
            # Project-specific named tenderer clause. A common issuer or a
            # tenderer from a different project does not qualify.
            project=norm(e.get('project_name') or '').split('施工')[0]
            if project and '招标人' in t and project in t:
                m=re.search(r'根据([^。；]{2,100}?)招标文件[^。；]{0,80}?招标人([\u4e00-\u9fff（）()]{5,60}?(?:有限公司|有限责任公司))',t)
                if m and project in m[1] and not e.get('tenderer'):put(e,'tenderer',m[2],c['refs'],'项目具名招标文件条款')
            # Field labels terminate at the next label, never consume the
            # next party. Wrapped contract total and uppercase amount kept.
            if len(payload['events'])==1 and '合同' in t:
                m=re.search(r'发包方[：:]([^：:。；]{2,80}?)(?=总承包方[：:]|$)',t)
                if m:put(e,'tenderer',m[1],c['refs'])
                m=re.search(r'合同含税含暂估价暂定总价[：:][^。；]*?[¥￥]('+NUM+r')元',t)
                if m:
                    put(e,'amount',value(m[1]),c['refs']);put(e,'amount_raw',m[0],c['refs']);put(e,'amount_scope','合同金额',c['refs'])
                    if '人民币' in m[0]:put(e,'currency','CNY',c['refs'])
    return payload

def apply(payload,doc,kind):
    return completed_transfers(equity(payload,doc),doc) if kind=='equity' else bid(payload,doc) if kind=='bid' else payload
