"""Development-reference agreement only; no blind-test or mock quality score."""
import argparse
import math
import re
from collections import Counter
from .common import ROOT,FIELDS,read,write,load_document

def position(event):
    # A transaction's quantity cell is more reliable than repeated cumulative
    # evidence, which may point every event to the same aggregate row.
    quantity=event.get('evidence',{}).get('pledged_shares',{})
    for bid in quantity.get('block_ids',[]):
        m=re.search(r'p(\d+)_(?:r\d+_)?(?:ocr_)?table_(\d+)_row_(\d+)_',bid)
        if m and int(m[3])>1:return tuple(map(int,m.groups()))
    candidates=[]
    for ev in event.get('evidence',{}).values():
        for bid in ev.get('block_ids',[]):
            match=re.search(r'p(\d+)_(?:r\d+_)?(?:ocr_)?table_(\d+)_row_(\d+)_' ,bid)
            if match: candidates.append(tuple(map(int,match.groups())))
    counts=Counter(p for p in candidates if p[2]>1)
    return counts.most_common(1)[0][0] if counts else None

def equal(a,b):
    if isinstance(a,(int,float)) and not isinstance(a,bool) and isinstance(b,(int,float)) and not isinstance(b,bool):
        return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-10)
    return a==b

def align(left,right):
    pairs=[]; remaining_left=set(range(len(left))); remaining_right=set(range(len(right)))
    # Only mutually unique candidates are paired. Never collapse identical rows.
    for key in (position,lambda e:(e.get('shareholder_name'),e.get('pledged_shares'),e.get('pledge_start_date_raw'),e.get('pledge_end_date_raw'))):
        lm={}; rm={}
        for i in remaining_left:
            k=key(left[i])
            if k and (not isinstance(k,tuple) or any(v is not None for v in k)): lm.setdefault(k,[]).append(i)
        for j in remaining_right:
            k=key(right[j])
            if k and (not isinstance(k,tuple) or any(v is not None for v in k)): rm.setdefault(k,[]).append(j)
        for k,ii in lm.items():
            jj=rm.get(k,[])
            if len(ii)==len(jj)==1:
                pairs.append((ii[0],jj[0])); remaining_left.remove(ii[0]); remaining_right.remove(jj[0])
    return pairs,sorted(remaining_left),sorted(remaining_right)

def evaluate(folders):
    references={d['document']['announcement_id']:d for d in read(ROOT/'evaluation_only/开发参考标注_非独立金标.json')}
    rows=[]; fields={f:Counter() for f in FIELDS}; used=set()
    for folder in folders:
        run=read(folder/'run.json'); aid=run['announcement_id']; load_document(aid)
        elapsed=run.get('elapsed_seconds')
        if elapsed is None and run.get('source_run_id'):
            elapsed=read(ROOT/'runs'/run['source_run_id']/'run.json').get('elapsed_seconds')
        if aid in used: raise ValueError('同一公告重复运行不能重复计入汇总')
        used.add(aid)
        if run['mode'] not in ('rules','ocr_rules','ocr_llm_live','ocr_llm_live_replay'): raise ValueError('模拟或AI原文复核结果禁止计入模型自动效果汇总')
        if run['status']!='completed': rows.append({'id':aid,'failed':True,'reference_events':len(references[aid]['events']),'predicted_events':None,'paired':0,'elapsed_seconds':elapsed}); continue
        pred=read(folder/'result.json'); ref=references[aid]; pairs,unmatched_ref,unmatched_pred=align(ref['events'],pred['events'])
        parsed=read(folder/'parsed.json'); blocks={b['block_id']:b for p in parsed['pages'] for b in p['blocks']}
        evidence_total=evidence_valid=0
        for a,b in pairs:
            for f in FIELDS:
                x=ref['events'][a].get(f); y=pred['events'][b].get(f)
                fields[f]['paired']+=1; fields[f]['equal']+=equal(x,y)
                fields[f]['reference_null']+=x is None; fields[f]['prediction_null']+=y is None
                if x is not None: fields[f]['reference_nonnull']+=1; fields[f]['nonnull_equal']+=equal(x,y)
        for event in pred['events']:
            for f in FIELDS:
                if event.get(f) is None: continue
                evidence_total+=1; ev=event.get('evidence',{}).get(f,{})
                refs=[blocks[k] for k in ev.get('block_ids',[]) if k in blocks]
                joined=re.sub(r'\s+','',''.join(b['text'] for b in refs))
                good=bool(refs) and len(refs)==len(ev.get('block_ids',[])) and set(ev.get('page',[]))=={b['page'] for b in refs}
                good=good and bool(ev.get('quotes')) and all(re.sub(r'\s+','',q) in joined for q in ev['quotes'])
                evidence_valid+=bool(good)
        rows.append({'id':aid,'failed':False,'reference_events':len(ref['events']),'predicted_events':len(pred['events']),
            'paired':len(pairs),'unmatched_reference':unmatched_ref,'unmatched_prediction':unmatched_pred,
            'evidence_valid':evidence_valid,'evidence_total':evidence_total,'elapsed_seconds':elapsed,
            'source_usage':pred.get('processing',{}).get('usage') or run.get('source_usage'),
            'scope_equal':ref['document'].get('scope_label')==pred['document'].get('scope_label')})
    return {'label':'开发参考一致性；AI初标不是独立金标','fields':fields,'documents':rows,
        'failure_count':sum(r['failed'] for r in rows),'document_count':len(rows),
        'matching':'表格位置优先，股东/股数/日期辅助，事件类型不作为硬条件；歧义配对保留未匹配',
        'llm_quality_score':None}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('runs',nargs='+');p.add_argument('--output',required=True);a=p.parse_args()
    write(a.output,evaluate([ROOT/'runs'/r for r in a.runs]))
