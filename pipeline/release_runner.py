"""Three-type formal entry; every stage remains separately inspectable."""
import copy,json,time,uuid
from .common import ROOT,read,write,now,sha,CONFIG,VERSION
from .release_guard import eligible
from .parser import parse
from .type_specs import fields,LABELS
from .model_pool import CapabilityClient
from .live_extraction import config
from .release_export import excel,roundtrip

def live_status():
    pool=read(ROOT/'config/免费模型顺序_v1425.json')
    for entry in pool['models']:
        client=CapabilityClient(entry,pool,config=config())
        if client.is_halted():continue
        return client.preflight()
    return {'ready':False,'reasons':['已授权模型均耗尽'],'free_only':True}

def live_preflight(aid):
    eligible(aid,True);gate=live_status()
    if not gate['ready']:raise PermissionError('；'.join(gate['reasons']))
    return gate

def strict_pledge_rules(payload):
    # Keep legacy rules as their own stage; no claim that new schema is model output.
    p={'scope_label':payload['document'].get('scope_label','待复核'),'scope_reason':payload['document'].get('scope_reason','冻结规则开发候选'),'events':copy.deepcopy(payload['events'])}
    for e in p['events']:
        e.setdefault('null_reasons',{})
        for f in fields('pledge'):
            if e.get(f) is None:e['null_reasons'][f]=e['null_reasons'].get(f) or '冻结规则未找到可确定本字段的原文；需核对，不能解释为否值'
    return p

def run(*args,**kwargs):
    from .source_cache import session
    with session():return _run(*args,**kwargs)

def _run(aid,mode='ocr_rules',scenario='valid',progress=lambda s:None,retry_pages=None,retry_of=None,receipt_recheck=None,allow_unused_repair=False,on_started=None):
    if mode not in ('rules','ocr_rules','ocr_llm','ocr_llm_live'):raise ValueError('未知模式')
    meta,_=eligible(aid,mode=='ocr_llm_live');kind=meta.get('doc_type','pledge')
    if mode=='ocr_llm_live' and not receipt_recheck:live_preflight(aid)
    rid=now().replace(':','').replace('.','')+'-'+uuid.uuid4().hex[:8];folder=ROOT/'runs'/rid;folder.mkdir(parents=True)
    info={'run_id':rid,'announcement_id':aid,'doc_type':kind,'mode':mode,'version':VERSION,'status':'running','started_at':now(),'new_api_calls':0};write(folder/'run.json',info);start=time.monotonic();doc=None
    if on_started:on_started(copy.deepcopy(info))
    if retry_of:info.update(retry_of=retry_of,retry_pages=retry_pages)
    try:
        progress('解析PDF原文；仅缺失区域调用本地OCR')
        doc=parse(aid,mode!='rules',progress,retry_pages=retry_pages,cache_namespace=CONFIG['ocr']['cache_namespace'])
        from .native_cells import recover as recover_native
        _,source_pdf=eligible(aid)
        doc=recover_native(doc,source_pdf)
        if kind=='pledge':
            from .table_graph import enrich
            from .structure import extract
            doc=enrich(doc)
            from .release_pledge_relations import enrich as completion_relations
            doc=completion_relations(doc);rule_result,_=extract(doc);candidate=strict_pledge_rules(rule_result)
            write(folder/'structure_adaptation.json',rule_result.get('processing',{}))
        else:
            from .multitype_structure import enrich
            from .rule_candidates import rules
            doc=enrich(doc,kind);candidate=rules(doc,kind)
        from .rule_protocol import normalize,check as rule_check
        original_candidate=copy.deepcopy(candidate)
        from .reliability import apply as reliability
        doc=reliability(doc)
        from .rule_interface import extract as source_rules
        candidate,source_rule_trace=source_rules(doc,kind,candidate)
        candidate,protocol_changes=normalize(candidate,kind)
        write(folder/'parsed.json',doc)
        write(folder/'rule_protocol_changes.json',protocol_changes)
        stages={'rules_raw':{'payload':original_candidate,'origin':'本次原始规则输出；未补齐协议','not_model_score':True},
                'rules':{'payload':candidate,'origin':'源规则候选；物理交易行恢复＋显式协议迁移','changes':protocol_changes,'source_rule_trace':source_rule_trace,'not_model_score':True}}
        payload=candidate;validation=rule_check(candidate,doc,kind);source_trace=source_rule_trace.get('source_trace',[])
        if mode in ('ocr_llm','ocr_llm_live'):
            if doc['status']!='parsed':raise ValueError('必需OCR区域未完成；禁止将不完整原文发送模型')
            if mode=='ocr_llm':
                from .model import mock_response
                raw=mock_response(doc,scenario);write(folder/'mock.json',{'text':raw,'is_mock':True})
                payload=json.loads(raw)
                if 'events' not in payload or 'refusal' in payload:raise ValueError('模拟错误输出已拒绝')
                if scenario=='fake_evidence':raise ValueError('虚构证据已拒绝')
                import jsonschema
                if kind=='pledge':
                    from .model import schema as mock_schema
                    contract=mock_schema()
                else:
                    from .type_specs import schema as mock_schema
                    contract=mock_schema(kind)
                jsonschema.Draft202012Validator(contract).validate(payload)
                stages['mock']={'payload':payload,'origin':'离线模拟；不是模型推理'}
            else:
                if receipt_recheck:
                    from .receipt_recheck import recheck
                    response=recheck(aid,doc,kind,receipt_recheck,allow_unused_repair)
                elif kind=='pledge':
                    from .release_pledge import extract
                    response=extract(doc,progress)
                else:
                    from .live_extraction import extract
                    response=extract(doc,kind,lambda x:write(folder/'checkpoint.json',x),progress)
                write(folder/'model.json',response);info['new_api_calls']=response['new_api_calls'];validation=response['validation'];source_trace=response.get('source_trace',[])
                info['transport_blocked']=bool(response.get('transport_blocked'))
                info['model_response_source']='真实请求收件不完整；保留失败/不确定记录' if info['transport_blocked'] else '新增真实HTTP响应' if info['new_api_calls'] else '已收真实响应回读；本次0HTTP'
                from .source_chunks import merge
                audits=response['part_audits']
                if kind=='pledge':
                    for name,key in [('raw_model','raw'),('reference_repaired','reference')]:
                        ps=[a[key] for a in audits if a.get(key)]
                        if ps:
                            p=copy.deepcopy(ps[0]);p['events']=[e for x in ps for e in x['events']];stages[name]={'payload':p,'origin':name}
                    if any(a.get('model_repair') for a in audits):
                        ps=[a['final'] for a in audits if a.get('final')]
                        if ps:
                            p=copy.deepcopy(ps[0]);p['events']=[e for x in ps for e in x['events']]
                            stages['model_repaired']={'payload':p,'origin':'限定字段模型修复；未需修复分块保持原响应','not_independent_accuracy':True}
                else:
                    for name,key in [('raw_model','raw_payload'),('reference_repaired','reference_repaired_payload'),('model_repaired','final_payload')]:
                        if name=='model_repaired' and not any(a.get('model_repair') for a in audits):continue
                        if name=='model_repaired' and any(a.get('model_repair',{}).get('status')=='failed' for a in audits):
                            stages[name]={'payload':None,'origin':'限定字段模型修复失败；未修复分块保持原响应',
                                          'failure_reason':'；'.join(a['model_repair']['error'] for a in audits if a.get('model_repair',{}).get('status')=='failed'),
                                          'source_parts':[a.get('final_payload') for a in audits]}
                            continue
                        if audits and all(a.get(key) for a in audits):
                            try:
                                trace_key={'raw_payload':'raw_source_trace','reference_repaired_payload':'reference_source_trace'}.get(key,'final_model_source_trace')
                                p,st=merge([(a[key],a.get(trace_key,a['source_trace'])) for a in audits]);stages[name]={'payload':p,'origin':name,'source_trace':st}
                            except ValueError as exc:
                                stages[name]={'payload':None,'origin':name,'merge_error':str(exc),'source_parts':[a[key] for a in audits]}
                                for index,a in enumerate(audits,1):stages[name+'_part_'+str(index)]={'payload':copy.deepcopy(a[key]),'origin':'原分块未合并；范围冲突保留','merge_error':str(exc)}
                                # A raw/model-stage merge failure remains in that stage.
                                # It must not overwrite an independently checked source-program result.
                    for name,key in [('raw_model','raw_payload'),('reference_repaired','reference_repaired_payload')]:
                        if name not in stages:
                            stages[name]={'payload':None,'origin':name,'failure_reason':'原响应未能按严格协议展开；原HTTP收件保留于model.json及source_receipt',
                                          'validation':[a.get('raw_validation' if name=='raw_model' else 'reference_repaired_validation') for a in audits]}
                payload=response['payload']
                program_changes=[c for a in audits for c in a.get('source_program_changes',a.get('business_program_changes_v1610',[]))]+response.get('business_program_changes_v1610',[])
                stages['source_program']={'payload':payload,'origin':'程序按原文处理；不计原始模型成绩','validation':validation,'source_trace':source_trace,'changes':program_changes}
                if payload and kind!='pledge':
                    from .release_source_program import apply
                    from .model_protocol import check
                    normalized,changes=apply(payload,doc,kind)
                    if changes:
                        checked=check(normalized,doc,kind,source_trace)
                        stages['source_program_before_v150']=copy.deepcopy(stages['source_program'])
                        stages['source_program']={'payload':normalized,'origin':'源程序处理；不计原始模型成绩','changes':changes,'validation':checked,'source_trace':source_trace}
                        payload=normalized;validation=checked
                        write(folder/'source_changes.json',changes)
                        if not checked['valid']:response['status']='quality_failed'
                write(folder/'stages.json',stages)
                if response['status']!='completed':
                    info.update(status='quality_failed',errors=validation['errors'],error='格式、证据或业务门禁未通过')
        from .rule_interface import check as business_check
        business=business_check(payload,doc,kind,source_rule_trace['inventory'] if mode in ('rules','ocr_rules') and source_rule_trace['inventory'] else None,source_trace=source_trace)
        validation['business']=business
        validation['errors']=validation.get('errors',[])+business['errors']
        validation['valid']=validation.get('valid',False) and business['valid'] and doc['reliability']['valid']
        if not doc['reliability']['valid']:
            info.update(status='partial_failure',error='必需解析区域未完成；保留原图、识别结果和重试入口',parse_failures=doc['reliability']['findings'])
        elif not validation['valid']:
            info.update(status='quality_failed',errors=validation['errors'],error='格式、证据或业务质量门禁未通过')
        stages['final']={'payload':payload,'origin':'真实模型候选待AI业务核验' if mode=='ocr_llm_live' else '模拟' if mode=='ocr_llm' else '源规则候选','validation':validation,'source_trace':source_trace,'not_independent_accuracy':True}
        if mode in ('rules','ocr_rules') and not validation['valid'] and doc['reliability']['valid']:
            info.update(status='partial_failure' if doc['status']!='parsed' else 'quality_failed',errors=validation['errors'],error='规则格式、证据或范围门禁未通过；旧默认通过标记已停用')
        result={'document':{**meta,'doc_type':kind,'scope_label':(payload or {}).get('scope_label','待复核'),'scope_reason':(payload or {}).get('scope_reason','未生成有效模型结果')},'events':(payload or {}).get('events',[]),'fields':fields(kind),'field_labels':LABELS,'source_sha256':doc['source_sha256'],'stages':stages,'source_trace':source_trace,'saved_at':now(),'revision':1,'reviewer':'AI自动处理候选','workflow_status':'待AI业务核验；非人工金标','processing':{'mode':mode,'validation':validation,'parser_key':doc['parser_key'],'ocr_flags':[{'page':p['page'],'flags':p['review_flags']} for p in doc['pages'] if p['review_flags']],'not_independent_accuracy':True}}
        result['processing']['rule_protocol_changes']=protocol_changes
        result['processing']['source_rule_trace']=source_rule_trace
        result['processing']['reliability']=doc['reliability']
        result['processing']['rule_structure_adaptation']=rule_result.get('processing',{}) if kind=='pledge' else None
        from .run_artifacts import save
        save(folder,info,result,doc,validation,response=response if mode=='ocr_llm_live' else None,progress=progress)
    except Exception as exc:
        partial=doc is not None and doc.get('status')!='parsed'
        info.update(status='partial_failure' if partial else 'failed',error=f'{type(exc).__name__}: {exc}')
        from .failure_triage import build as triage
        info['failure_triage']=triage(info,{'errors':[info['error']]},doc or {},None)
        write(folder/'failure-triage.json',info['failure_triage'])
        if doc is not None:
            write(folder/'parsed.json',doc)
            info['parse_failures']=doc.get('reliability',{}).get('findings',[])
    info.update(finished_at=now(),elapsed_seconds=round(time.monotonic()-start,3));write(folder/'run.json',info);return info
