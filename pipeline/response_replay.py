"""Replay stored model stages through current source processing with zero network calls."""
import copy
from .common import now
from .model_protocol import prepare_document,check,repair
from .gates import combine
from .source_chunks import merge

def replay(original,doc,kind):
    response=copy.deepcopy(original);d=prepare_document(doc,kind)
    response['original_validation']=copy.deepcopy(original.get('validation'))
    response['original_status']=original.get('status')
    response['original_new_api_calls']=original.get('new_api_calls')
    audits=response['part_audits'];changes=[]
    from .agreement_sources import consolidate
    complete_receipts=not original.get('transport_blocked') and original.get('received_parts',len(audits))==original.get('planned_parts',len(audits))
    from .semantic_sources import clean_rows
    p,trace=clean_rows(d,kind) if complete_receipts else (None,[])
    links=[{'method':'shared_semantic_source','source_only':True,'raw_candidates_preserved':True,'source_ids':[t['transaction_anchor'] for t in trace]}] if p is not None else []
    if p is None:p,trace,links=consolidate(audits,d) if kind=='equity' and complete_receipts else (None,[],[])
    if p is None and complete_receipts:
        from .source_reconstruction import reconstruct
        p,trace,links=reconstruct(d,kind)
    if p is not None:
        changes=links
    else:
        parts=[]
        from .field_semantics import normalize
        from .business_program import apply as business
        from .release_source_program import apply
        for a in audits:
            src=a.get('final_payload') or a.get('reference_repaired_payload') or a.get('raw_payload')
            if src is None:continue
            st=copy.deepcopy(a.get('final_model_source_trace',a.get('source_trace',[])))
            fixed,cs,observations=normalize(src,d,kind,st)
            fixed,more,pending=business(fixed,d,kind,st);cs+=more
            fixed,more=apply(fixed,d,kind);cs+=more
            fixed,more=repair(fixed,d,kind,st);cs+=more
            if kind=='bid':
                from .bid_anchors import repair_trace
                st,more=repair_trace(fixed,st,d);cs+=more
            parts.append((fixed,st));changes+=cs
        p,trace=merge(parts) if len(parts)==len(audits) and parts else (None,[])
    validation=combine(check(p,d,kind,trace),p,d,kind,trace=trace)
    if not complete_receipts:
        validation['errors']=list(dict.fromkeys(validation['errors']+['原始HTTP收件不完整或发送状态不确定；源程序候选不能掩盖传输失败']))
        validation['valid']=False
    response.update(payload=p,source_trace=trace,validation=validation,status='completed' if validation['valid'] else 'quality_failed',new_api_calls=0,
                    no_new_model_inference=True,source_program_not_model_score=True,
                    business_program_changes_v1610=changes,source_program_method='stored_response_shared_semantics',
                    original_part_stages_preserved=True,finished_at=now())
    return response
