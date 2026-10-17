"""Explicit receipt recheck. Reuse raw receipts, at most one unused repair."""
import copy,json,re
from .common import ROOT,read,write,sha,now,VERSION as RELEASE_VERSION
from .gates import combine
from .model_protocol import check
from .live_extraction import config,prepare,patch_request,apply_patch
from .model_pool import CapabilityRouter
from .release_pledge import check as pledge_check
from .release_io import exclusive

def recheck(aid,doc,kind,source_run,allow_unused_repair=False):
    if not re.fullmatch(r'[A-Za-z0-9+_-]+',source_run):raise ValueError('无效历史运行ID')
    source=ROOT/'runs'/source_run
    meta=read(source/'run.json');original=read(source/'model.json');parsed=read(source/'parsed.json')
    if meta['announcement_id']!=aid or meta['mode']!='ocr_llm_live' or parsed['source_sha256']!=doc['source_sha256']:raise ValueError('响应所属公告/模式或原文哈希不符')
    if kind!='pledge' and not allow_unused_repair:
        from .rule_interface import replay
        response=replay(original,doc,kind)
        response.update(original_receipt_run=source_run,original_model_sha256=sha(source/'model.json'),original_raw_response_unchanged=True)
        write(ROOT/'cache/recheck-program'/RELEASE_VERSION/source_run/'rechecked.json',response)
        return response
    if kind=='pledge' and not allow_unused_repair and doc.get('table_structure',{}).get('historical_transactions'):
        from .rule_interface import extract
        from .type_specs import fields
        base={'scope_label':'待复核','scope_reason':'更正后物理表重建；更正前表保留历史，不新增交易','events':[]}
        candidate,details=extract(doc,kind,base)
        for e in candidate['events']:
            for key in list(e):
                if key not in ['record_id',*fields(kind),'null_reasons','evidence']:e.pop(key)
            for f in fields(kind):
                if e.get(f) is None:
                    e['evidence'][f]={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'本字段无确定源证据'}
        validation=pledge_check(candidate,doc)
        response=copy.deepcopy(original)
        response.update(payload=candidate,validation=validation,status='completed' if validation['valid'] else 'quality_failed',
                        new_api_calls=0,no_new_model_inference=True,source_program_not_model_score=True,
                        business_program_changes_v1610=[{'method':'corrected_current_table_reconstruction','historical_anchors':[r['anchor'] for r in doc['table_structure']['historical_transactions']],'not_raw_model_score':True}],
                        original_receipt_run=source_run,original_model_sha256=sha(source/'model.json'),original_raw_response_unchanged=True)
        write(ROOT/'cache/recheck-program'/RELEASE_VERSION/source_run/'rechecked.json',response)
        return response
    response=copy.deepcopy(original);calls=0;folder=ROOT/'cache/recheck-v166'/source_run
    with exclusive(folder):
        for a in response['part_audits']:
            p=a.get('final') if kind=='pledge' else a.get('final_payload')
            trace=a.get('source_trace',[])
            v=pledge_check(p,doc) if p and kind=='pledge' else combine(check(p,doc,kind,trace,a.get('final_scope_basis')),p,doc,kind) if kind!='pledge' else {'valid':False,'errors':['未收到可用原响应']}
            a['rechecked_validation']=v
            # A prior repair or failed/unconfirmed send consumes this slot.
            if (allow_unused_repair or (folder/'repair-received.json').exists()) and kind!='pledge' and not v['valid'] and p and not a.get('model_repair') and len(response['part_audits'])==1:
                d,rs=prepare(doc,kind);r=rs[0]
                aa={**a,'reference_repaired_payload':p,'reference_repaired_validation':v,'scope_basis':a.get('final_scope_basis')}
                request=patch_request(aa,r,doc,kind)
                if request:
                    write(folder/'repair-request.json',{'messages':request['messages'],'response_format':request['response_format'],'source_run':source_run,'source_model_sha256':sha(source/'model.json'),'source_only':True,'old_answers_in_input':False})
                    received=folder/'repair-received.json';attempt=folder/'repair-attempt.json'
                    try:
                        if received.exists():receipt=read(received)
                        elif attempt.exists():raise PermissionError('限定修复已失败或收件不确定；不盲目重发')
                        else:
                            write(attempt,{'state':'sending','time':now()});router=CapabilityRouter(read(ROOT/'config/免费模型顺序_v1425.json'),config(),max_calls=3)
                            try:receipt=router.call(request['messages'],request['response_format']);calls=router.calls
                            except Exception:
                                calls=router.calls;raise
                            write(received,receipt);write(attempt,{'state':'received','time':now(),'request_id':receipt['request_id']})
                        if request['mode']!='limited_fields_once':raise ValueError('收件重查只支持一次限定字段修复；覆盖插删需新的明确实验')
                        patched,basis,changes=apply_patch(json.loads(receipt['text']),p,a.get('final_scope_basis'),doc,request)
                        fv=combine(check(patched,doc,kind,trace,basis),patched,doc,kind)
                        a['model_repair']={'raw_payload':patched,'reference_repaired_payload':patched,'model_changes':changes,'reference_repaired_validation':fv,'source_receipt':received.relative_to(ROOT).as_posix(),'mode':'limited_fields_once','origin':'真实模型限定字段修复'}
                        a['final_payload']=patched;a['source_program_payload']=patched;a['source_program_validation']=fv;a['final_scope_basis']=basis;a['rechecked_validation']=fv;response['payload']=patched;response['model_payload']=patched;response['source_trace']=trace
                    except Exception as exc:
                        if not received.exists():write(attempt,{'state':'failed_or_uncertain','time':now(),'error':str(exc)})
                        a['recheck_repair_error']=str(exc)
                        a['model_repair']={'status':'failed','error':str(exc),'source_receipt':received.relative_to(ROOT).as_posix() if received.exists() else None,'source_receipt_sha256':sha(received) if received.exists() else None,'mode':'limited_fields_once','origin':'真实模型限定修复未通过；原响应保存'}
                        a['rechecked_validation']['errors'].append('限定修复失败：'+str(exc));a['rechecked_validation']['valid']=False
        p=response.get('payload');v=pledge_check(p,doc) if p and kind=='pledge' else combine(check(p,doc,kind,response.get('source_trace',[])),p,doc,kind) if kind!='pledge' else {'valid':False,'errors':['没有可用响应']}
        v['errors']=list(dict.fromkeys(v['errors']+[e for a in response['part_audits'] for e in a['rechecked_validation']['errors']]))
        v['valid']=not v['errors'];response.update(validation=v,status='completed' if v['valid'] else 'quality_failed',new_api_calls=calls,original_receipt_run=source_run,original_model_sha256=sha(source/'model.json'),recheck_time=now(),original_raw_response_unchanged=True)
        write(folder/'rechecked.json',response)
    return response
