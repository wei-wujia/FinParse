"""Derived read-only checks; never mutate original stages or run records."""
from pathlib import Path
from .common import ROOT,fingerprint,read,write,now
from .verified_files import sha

VERSION='stage-source-chain-2'
from .dependencies import declaration
DEPENDENCIES=tuple(p.removeprefix('pipeline/') for p in declaration()['source_files'] if p.startswith('pipeline/'))

def code_hashes(root):
    from .dependencies import hashes
    return hashes(root,domain="validation")

def effective_status(original,audit):
    # A read-only recheck cannot turn an interrupted or failed run into success.
    if original not in ('completed','quality_failed','partial_failure'):return original
    if not audit.get('parse_reliability',{}).get('valid',False):return 'partial_failure'
    if audit.get('semantic_stage_status') not in (None,'passed'):return 'quality_failed'
    if audit.get('checkable') and (not audit.get('structure_passed') or audit['evidence']['numerator']!=audit['evidence']['denominator'] or not audit.get('business',{}).get('valid',False)):return 'quality_failed'
    return original

def audit_stages(result,doc,root=None,stage_names=None,input_code_hashes=None):
    from .source_cache import session
    with session():return _audit_stages(result,doc,root,stage_names,input_code_hashes)

def _audit_stages(result,doc,root=None,stage_names=None,input_code_hashes=None):
    from .quality_metrics import inspect_payload
    from .business_gate import check as business
    from .reliability import inspect as reliability
    root=Path(root or ROOT)
    source_sha=result.get('source_sha256') or (doc.get('source_sha256') if result.get('historical_result') else None);source_ok=bool(source_sha) and source_sha==doc.get('source_sha256')
    file=root/'data/pdfs'/result.get('document',{}).get('filename','')
    source_ok=source_ok and file.is_file() and file.parent.resolve()==(root/'data/pdfs').resolve() and sha(file)==source_sha
    kind=result.get('document',{}).get('doc_type','pledge')
    key=fingerprint({'version':VERSION,'codes':input_code_hashes or code_hashes(root),'result':result,'doc':doc,'source_ok':source_ok,'stage_names':stage_names});cache=root/'quality/stages'/f'{key}.json'
    if cache.exists():return {**read(cache),'cache_source':'input_hash_cache'}
    rows={};inventory=None
    for name,stage in result.get('stages',{}).items():
        if stage_names is not None and name not in stage_names:continue
        payload=stage.get('payload');errors={'format':[],'evidence':[],'business':[],'parse':[]}
        try:
            a=inspect_payload(payload,doc,kind,source_ok)
            errors['format']=a['structure_errors']
            errors['evidence']=[f for f in a['field_checks'] if not f['valid']]
            b=business(payload,doc,kind,inventory=inventory,source_trace=stage.get('source_trace',result.get('source_trace',[]) if name=='final' else [])) if isinstance(payload,dict) and isinstance(payload.get('events'),list) else {'valid':False,'errors':[{'path':'payload','reason':'未形成可检查事件对象'}]}
            if 'coverage' in b:inventory=b['coverage']['inventory']
            errors['business']=b['errors'];rel=reliability(doc)
            is_model=result.get('processing',{}).get('mode')=='ocr_llm_live' or result.get('processing',{}).get('requires_semantic_recheck') or result.get('historical_result') or name=='ai_source_review'
            if is_model and name not in ('rules','rules_raw','verified','previous_verified') and a['checkable']:
                # Literal citations alone cannot establish field meaning. Apply
                # the actual model field/row association contract again.
                from .type_specs import fields
                view={k:payload[k] for k in ('scope_label','scope_reason','events')}
                view['events']=[{k:e[k] for k in ('record_id',*fields(kind),'null_reasons','evidence') if k in e} for e in payload['events']]
                trace=stage.get('source_trace',result.get('source_trace',[]) if name=='final' else [])
                from .rule_interface import validate_candidate
                semantic=validate_candidate(payload,doc,kind,trace)
                from .gates import categorized_errors
                for item in categorized_errors(semantic):
                    cat=item.get('category','business');errors[cat if cat in errors else 'business'].append(item)
            if not rel['valid']:errors['parse']=rel.get('findings',[{'reason':'必需解析区域失败'}])
            status='not_checkable' if not a['checkable'] else 'partial_failure' if not rel['valid'] else 'quality_failed' if any(errors.values()) else 'passed'
            rows[name]={'status':status,'origin':stage.get('origin'),'checkable':a['checkable'],'event_count':a.get('event_count'),'structure_passed':a['structure_passed'],'evidence':a['evidence'],'coverage':b.get('coverage'),'errors_by_category':errors,'original_validation':stage.get('validation'),'merge_error':stage.get('merge_error'),'failure_reason':stage.get('failure_reason'),'source_verified':source_ok}
        except Exception as exc:rows[name]={'status':'not_checkable','checkable':False,'check_error':f'{type(exc).__name__}: {exc}','errors_by_category':errors}
    out={'version':VERSION,'checked_at':now(),'input_hash':key,'stages':rows,'cache_source':'new_local_check','new_API_calls':0,'notice':'当前代码只读复检；保留原运行状态与各阶段原值。AI核验与源程序结果不计作原始模型成绩。'}
    write(cache,out);return out
