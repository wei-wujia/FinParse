"""Use a fully checked whole-source candidate after complete stored receipts.

No model values, review answers, IDs or external documents are used to create
the candidate. If the strict source/evidence contract fails, keep the original
replay path; reconstruction must never turn weak source evidence into success.
"""
import copy

def reconstruct(doc,kind):
    from .rule_interface import extract
    from .rule_protocol import normalize
    from .type_specs import fields
    from .rule_interface import validate_candidate
    base={'scope_label':'待复核','scope_reason':'整份本公告的直接源事项重建；不读取模型或核验答案','events':[]}
    candidate,details=extract(doc,kind,base)
    if not details.get('inventory') or not candidate.get('events'):return None,[],[]
    candidate,changes=normalize(candidate,kind)
    trace=copy.deepcopy(details.get('source_trace',[]))
    if not trace:
        trace=[{'record_id':e['record_id'],'transaction_anchor':e.get('source_anchor'),
                'holding_headers':{},'ratio_unit_refs':{}} for e in candidate['events']]
    for e in candidate['events']:
        for key in list(e):
            if key not in ['record_id',*fields(kind),'null_reasons','evidence']:e.pop(key)
    valid=validate_candidate(candidate,doc,kind,trace)
    if not valid['valid']:return None,[],[]
    return candidate,trace,[{'method':'checked_whole_source_reconstruction','source_only':True,
                            'source_ids':[r['anchor'] for r in details['inventory']],
                            'strict_validation_passed':True,'not_raw_model_score':True}]
