"""Direct group currency, completed transfer terms and investment scope proofs.

No document identifiers or expected numerical answers occur in these rules.
"""
import copy,re
from decimal import Decimal
from datetime import date
from source_relations import *
import source_relations as previous

def sentences(doc):
    out=[]
    for page in doc['pages']:
        lines=[b for b in page['blocks'] if b['block_type']!='table_cell' and not re.fullmatch(r'\d+',norm(b['text']))]
        for group in q.clause_groups(lines):
            text='';positions=[]
            for b in group:
                start=len(text);text+=norm(b['text']);positions.append((start,len(text),b))
            for m in re.finditer(r'[^。；]+[。；]?',text):
                refs=[b for start,end,b in positions if start<m.end() and end>m.start()]
                out.append({'text':m[0],'refs':refs,'positions':[(a-m.start(),b-m.start(),ref) for a,b,ref in positions if a<m.end() and b>m.start()]})
    return out

def group_plan_currency(doc):
    rows=plan_rows(doc);proofs=[]
    table_keys={(b['page'],b['table_index']) for r in rows for b in r['refs'] if b['block_type']=='table_cell'}
    if len(table_keys)!=1 or not rows:return []
    page,table=next(iter(table_keys));header=min(b['bbox'][1] for r in rows for b in r['refs'])
    # A literal currency clause introduces this very table, not another plan.
    for s in sentences(doc):
        text=s['text'];refs=s['refs']
        if not re.search(r'拟(?:合计)?增持金额.{0,25}人民币',text):continue
        intro=re.search(r'拟增持股份的金额情况如下|具体增持金额.{0,8}如下',text)
        if not intro:continue
        refs=[ref for start,end,ref in s['positions'] if start<intro.end()]
        if refs[-1]['page']!=page or not 0<=header-refs[-1]['bbox'][3]<=80:continue
        if any(x in text for x in ['美元','港元','欧元']):continue
        proofs.append(unique(refs+[b for r in rows for b in r['refs'] if b['block_type']=='table_cell' and re.search('拟增持金额|姓名',norm(b['text']))]))
    return proofs[0] if len(proofs)==1 else []

def completed_transfer_proofs(doc):
    out=[]
    for s in sentences(doc):
        m=re.search(r'本次权益变动涉及.{0,35}?(?:合计)?(?P<quantity>\d[\d,]*)股股份已于(?P<year>\d{4})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日完成过户登记',s['text'])
        if not m:continue
        value=int(m['quantity'].replace(',',''))
        day=date(int(m['year']),int(m['month']),int(m['day'])).isoformat()
        out.append({'value':value,'date':day,'refs':s['refs']})
    return out

def completed_transfer_candidates(event,field,doc):
    if field not in ('shares','change_ratio') or event.get('event_status')!='已完成':return []
    if event.get('subject_role') not in ('转让方','受让方'):return []
    completed=completed_transfer_proofs(doc)
    if len({(x['value'],x['date']) for x in completed})!=1:return []
    completion=completed[0];owner_names=identity_names(event.get('subject_name'),doc)
    role_refs=[blocks(doc)[i] for i in event['evidence']['subject_role']['block_ids']]
    if not party_role(event,role_refs,doc):return []
    result=[]
    for s in sentences(doc):
        text=s['text']
        # A sole recipient receives the explicitly stated aggregate. Never copy
        # that aggregate to each sender, and never derive from holdings columns.
        m=re.search(r'(?P<senders>[^。；]{2,280})将其合计持有.{0,25}?(?P<num>\d[\d,]*)股(?:股份)?\(占(?P<den>公司股份总数|公司总股本)的?(?P<ratio>\d+(?:\.\d+)?)%\)转让给(?P<receiver>[^。；]{2,150})',text)
        if m and event['subject_role']=='受让方' and any(n and n in m['receiver'] for n in owner_names):
            if re.search('、|共同|分别|及另一|和另一',m['receiver']):continue
            value=Decimal(m['num'].replace(',',''))
            if value!=completion['value']:continue
            refs=unique(s['refs']+completion['refs']+role_refs)
            result.append({'value':value if field=='shares' else Decimal(m['ratio'])/100,
                'refs':refs,'raw':m['num']+'股' if field=='shares' else m['ratio']+'%',
                'relation':'sole_named_receiver_of_explicit_completed_transfer',
                'completion_date':completion['date'],'denominator':'公司总股本','clause':text})
        if field!='shares' or event['subject_role']!='转让方':continue
        # Respectively ordered names and explicitly stated amounts are source
        # values, not before/after differences. Only one completed contract.
        m=re.search(r'(?P<a>[^、，。；]{2,40})、(?P<b>[^、，。；]{2,40})将其分别持有.{0,30}?(?P<n1>\d[\d,]*)股股份、(?P<n2>\d[\d,]*)股股份(?:直接协议)?转让给(?P<receiver>[^。；]{2,100})',text)
        if not m:continue
        match_a=any(n and n in m['a'] for n in owner_names);match_b=any(n and n in m['b'] for n in owner_names)
        if match_a==match_b:continue
        a=int(m['n1'].replace(',',''));b=int(m['n2'].replace(',',''))
        # Addition is a consistency guard; it never produces an extracted value.
        if a+b!=completion['value']:continue
        if not any(n and n in (m['a'] if match_a else m['b']) for n in owner_names):continue
        receiver_proven=False
        for r in sentences(doc):
            if '将其合计持有' in r['text'] and str(completion['value']) in r['text'].replace(',','') and '转让给' in r['text'] and norm(m['receiver']).rstrip('。') in r['text']:
                receiver_proven=True;break
        if not receiver_proven:continue
        value=a if match_a else b
        result.append({'value':Decimal(value),'refs':unique(s['refs']+completion['refs']+role_refs),
             'raw':m['n1' if match_a else 'n2']+'股股份',
             'relation':'explicit_respective_terms_linked_to_completed_same_transfer',
             'completion_date':completion['date'],'clause':text})
    return result

def candidates(event,field,doc):
    return previous.candidates(event,field,doc)+completed_transfer_candidates(event,field,doc)

def install_business():
    return candidates,previous.literal

def investment_scope(doc):
    ss=sentences(doc);bs=blocks(doc)
    stated=doc['document'].get('publish_date') or doc['document'].get('announcement_date') or doc['document'].get('date')
    years=re.findall(r'公告编号[：:](\d{4})-',norm(''.join(b['text'] for b in bs.values() if b['page']==1)))
    if len(years)!=1:return None
    year=int(years[0]);history=[];capital=[];current=[]
    for s in ss:
        t=s['text']
        m=re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日.{0,100}?被确定为.{0,80}?中标方',t)
        if m:
            if int(m[1])>=year:return None
            history.append({'date':date(int(m[1]),int(m[2]),int(m[3])).isoformat(),'refs':s['refs']})
        if re.search(r'拟以.{0,40}出资',t) and re.search('增资形式入股',t):capital.append(s)
        if '本次出资构成关联交易' in t:current.append(s)
        if re.search(r'近日.{0,25}(?:中标通知书|确定为.{0,20}中标)|近期收到.{0,25}中标通知',t):return None
    if not history or len({h['date'] for h in history})!=1 or not capital or not current:return None
    linked=[]
    for s in capital:
        if '本项目招标文件' not in s['text']:continue
        for h in history:
            before=h['refs'][-1];after=s['refs'][0]
            if before['page']==after['page'] and 0<=after['bbox'][1]-before['bbox'][3]<=80:linked.append(s)
    if not linked:return None
    capital=linked
    refs=unique([b for h in history for b in h['refs']]+[b for s in capital+current for b in s['refs']])
    return {'policy':'focal_project_disclosed_bid_v1429_r2','historical_bid_date':history[0]['date'],
      'announcement_year':year,'current_matter':'拟出资及关联交易审议',
      'scope_label':'目标公告','events_current_bid':0,'disclosed_focal_bid_events':1,
      'reason':'公告同时明确披露同一核心项目的既有中标事实与本次拟出资。保留原文明示的既有中标，不将其日期改为本次出资日期；投资额不作中标金额。较早日期不能单独证明已经在其他公告披露，是否首次披露未核实。',
      'source_ids':[b['block_id'] for b in refs],'quotes':[b['text'] for b in refs],
      'scope_is_for':'公告披露的核心项目中标事实；当前拟出资另存，明确区分发生与披露日期'}
