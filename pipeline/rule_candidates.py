"""Recognize source-confirmed split 成交通知 titles without treating prior pre-bids as awards."""
import re
from .multitype import rules as old_rules,blank_event,set_field
from .multitype_structure import norm

def transaction_title(doc):
    first=doc['pages'][0];lines=[b for b in first['blocks'] if b['block_type']!='table_cell' and b['bbox'][3]<=first['height']*.6]
    for n,b in enumerate(lines):
        joined=b['text'];refs=[b]
        for nxt in lines[n+1:n+3]:
            if '公告' in norm(joined) or not 0<=nxt['bbox'][1]-refs[-1]['bbox'][3]<=24:break
            joined+=nxt['text'];refs.append(nxt)
        text=norm(joined)
        if '成交通知书' in text and text.startswith('关于') and text.endswith('公告'):
            # Metadata only corroborates a title physically located in the source.
            # The PDF title is the source. Catalog titles can be truncated.
            meta=norm(doc['document'].get('title',''))
            if meta and (meta in text or re.sub('的公告$','',text) in meta):return refs
    return []

def rules(doc,kind):
    old=old_rules(doc,kind)
    if kind!='bid' or old['events'] or old['scope_label']=='相关但非目标公告':return old
    title_refs=transaction_title(doc)
    if not title_refs:return old
    lines=[b for p in doc['pages'] for b in p['blocks'] if b['block_type']!='table_cell']
    project=[(b,re.search(r'项目名称\s*[：:]\s*(.+)',b['text'])) for b in lines];project=[(b,m) for b,m in project if m]
    confirmations=[]
    for n,b in enumerate(lines):
        if '确定' not in b['text']:continue
        refs=[b];text=norm(b['text'])
        if n+1<len(lines) and lines[n+1]['page']==b['page'] and 0<=lines[n+1]['bbox'][1]-b['bbox'][3]<=24:refs.append(lines[n+1]);text+=norm(lines[n+1]['text'])
        m=re.search(r'确定(.{2,60}?)为该项目的合同成交单位',text)
        if m:confirmations.append((refs,m[1]))
    if len(project)==1 and not confirmations:
        # Current receipt paragraph and an explicit labelled winner are required.
        # Historical pre-award paragraphs are not formal award confirmations.
        receipt=[]
        for n,b in enumerate(lines):
            if not re.search(r'(近日|本次|现已|日前)',b['text']):continue
            refs=[b]
            for nxt in lines[n+1:n+3]:
                if nxt['page']!=b['page'] or not 0<=nxt['bbox'][1]-refs[-1]['bbox'][3]<=24:break
                refs.append(nxt)
            t=norm(''.join(x['text'] for x in refs))
            if re.search(r'收到.{0,8}《成交通知书》',t) and re.search(r'被确定为.{2,100}的成交单位',t):receipt.append(refs)
        winners=[]
        for b in lines:
            m=re.search(r'(?:^|[、\s])成交单位\s*[:：]\s*([^，。；]+)',b['text'])
            if m:winners.append((b,m[1].strip()))
        if len(receipt)==1 and len(winners)==1:
            b,entity=winners[0];confirmations=[(receipt[0]+[b],entity)]
    if len(project)!=1 or len(confirmations)!=1:
        return {'scope_label':'待复核','scope_reason':'已定位成交通知标题，但项目/成交单位无法唯一关联，未猜事件','events':[]}
    b,m=project[0];refs,entity=confirmations[0];e=blank_event('bid',b['block_id'])
    set_field(e,'project_name',m[1].strip().rstrip('。'),[b]);set_field(e,'event_type','正式中标',title_refs+refs)
    set_field(e,'event_status','已中标',refs);set_field(e,'winning_entity',entity,refs)
    e['null_reasons']['amount']='原文披露项目投资规模，未唯一标明本次合同成交金额；不得以标题约数或项目总投资替代'
    e['null_reasons']['company_amount']='未直接披露本公司份额成交金额，不根据项目投资规模计算'
    return {'scope_label':'目标公告','scope_reason':'PDF相邻标题行及正文明确当次成交单位；历史预中标只作背景，保守候选待业务复核','events':[e]}

