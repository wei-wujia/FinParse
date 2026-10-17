"""Bridge a priced prose row's logical ID to a unique literal amount block."""
import copy,re
from decimal import Decimal
from .source_rules import bid_inventory,norm

def bindings(doc):
    if not doc.get('document'):return []
    rows=[]
    for row in bid_inventory(doc):
        raw=re.search(r'\d[\d,]*(?:\.\d+)?',row['amount_raw'])
        token=raw[0].replace(',','') if raw else ''
        candidates=[b for b in row['refs'] if token and re.search(r'(?<![\d.])'+re.escape(token)+r'(?![\d.])',norm(b['text']).replace(',',''))]
        ids=list(dict.fromkeys(b['block_id'] for b in candidates))
        rows.append({'logical_anchor':row['anchor'],'canonical_anchor':ids[0] if len(ids)==1 else None,
                     'identifier':row['identifier'],'amount':row['amount'],'raw_amount':row['amount_raw'],
                     'source_ids':[b['block_id'] for b in row['refs']],
                     'binding_proof':'原文明示标段/包组编号＋该组金额＋金额所在唯一物理区块；不按行号或相近金额配对'})
    return rows

def unique_match(event,anchor,rows):
    code=norm(event.get('project_identifier') or '')
    name=norm(event.get('project_name') or '')
    matches=[]
    for r in rows:
        if not r['canonical_anchor'] or (anchor not in r['source_ids'] and anchor!=r['logical_anchor']):continue
        if code!=norm(r['identifier']) and norm(r['identifier']) not in name:continue
        if event.get('amount') is None or Decimal(str(event['amount']))!=Decimal(str(r['amount'])):continue
        cited=set(event.get('evidence',{}).get('amount',{}).get('block_ids',[]))
        if r['canonical_anchor'] not in cited:continue
        matches.append(r)
    return matches[0] if len(matches)==1 else None

def repair_trace(payload,trace,doc):
    out=copy.deepcopy(trace);changes=[];rows=bindings(doc);events={e['record_id']:e for e in (payload or {}).get('events',[])}
    for t in out:
        e=events.get(t.get('record_id'))
        if not e:continue
        match=unique_match(e,t.get('transaction_anchor'),rows)
        if match and t['transaction_anchor']!=match['canonical_anchor']:
            before=t['transaction_anchor'];t['transaction_anchor']=match['canonical_anchor']
            proof={'record_id':t['record_id'],'field':'transaction_anchor','before':before,'after':t['transaction_anchor'],
                   'logical_anchor':match['logical_anchor'],'source_ids':match['source_ids'],'reason':match['binding_proof'],
                   'business_values_unchanged':True,'origin':'程序源锚点规范化；不算原始模型成绩'}
            t['source_anchor_repair']=proof;changes.append(proof)
    return out,changes

def registry(doc):
    rows=bindings(doc)
    if not rows or any(not r['canonical_anchor'] for r in rows) or len({r['canonical_anchor'] for r in rows})!=len(rows):return None
    return {'version':'priced-bid-prose-1.6.11','uses_AI_annotations':False,'views':[
        {'anchor':r['canonical_anchor'],'logical_anchor':r['logical_anchor'],'lot':r['identifier'],
         'kind':'unique_explicit_priced_bid_group','name_refs':r['source_ids'],'not_aggregate':True} for r in rows]}
