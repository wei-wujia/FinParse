"""Bind a split, explicit completed pledge clause to its own physical row."""
import copy,re
from business_relations import sentences,unique
from pipeline.multitype_structure import norm
def enrich(doc):
    out=copy.deepcopy(doc);bs={b['block_id']:b for p in out['pages'] for b in p['blocks']}
    for row in out.get('table_structure',{}).get('transactions',[]):
        anchor=bs[row['anchor']];name=row['shareholder'];proof=[]
        if not name:continue
        for s in sentences(out):
            t=s['text'];refs=s['refs']
            if name not in t or not re.search(r'办理了.{0,20}质押|已办理.{0,20}质押|已完成.{0,20}质押',t):continue
            if re.search(r'曾|此前|历史|拟办理|计划|解除.{0,10}质押',t):continue
            if any(b['page']!=anchor['page'] for b in refs):continue
            if not 0<=anchor['bbox'][1]-refs[-1]['bbox'][3]<=240:continue
            proof.append(refs)
        if len(proof)!=1:continue
        refs=unique(proof[0]);ids=[b['block_id'] for b in refs]
        row['candidates']['event_status'].append({'block_ids':ids+[row['anchor']], 'data_ids':ids,'header_ids':[],
            'method':'explicit_completed_clause_same_named_subject_above_transaction','subject':name,'relation_checks':{'same_page':True,'physical_gap_max':240,'no_plan_or_history':True}})
    return out

