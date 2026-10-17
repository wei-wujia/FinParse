from .multitype import *
from .rule_candidates import rules
from .equity_sources import check as validate, same_value, source_process
from .live_equity_v1420 import extract as extract_live
PROMPT="v1420-equity-source-1"
def run(aid,mode='ocr_rules',scenario='valid',progress=lambda s:None,retry_pages=None):
    meta,_=load_document(aid);kind=meta.get('doc_type','pledge')
    if kind=='pledge':
        from .runner import run as pledge_run
        return pledge_run(aid,mode,scenario,progress,retry_pages=retry_pages)
    if mode not in ('rules','ocr_rules','ocr_llm','ocr_llm_live'):raise ValueError('无效模式')
    rid=now().replace(':','').replace('.','')+'-'+uuid.uuid4().hex[:8];folder=ROOT/'runs'/rid;folder.mkdir()
    info={'run_id':rid,'announcement_id':aid,'doc_type':kind,'mode':mode,'status':'running','started_at':now(),'version':'1.4.20'};write(folder/'run.json',info);start=time.monotonic()
    try:
        doc=parse(aid,mode!='rules',progress,retry_pages=retry_pages,cache_namespace='v140')
        from .multitype_structure import enrich
        from .multitype_chunks import prepare
        from .source_chunks import public_plan
        doc=enrich(doc,kind);write(folder/'parsed.json',doc);write(folder/'table_structure.json',doc['multitype_structure'])
        try:write(folder/'chunk_plan.json',public_plan(prepare(doc,kind)))
        except ValueError as exc:write(folder/'chunk_plan.json',{'status':'blocked','error':str(exc)})
        candidate=rules(doc,kind);write(folder/'rules.json',candidate);payload=candidate
        if mode in ('ocr_llm','ocr_llm_live'):
            if doc['status']!='parsed':raise ValueError('必需OCR区域不完整，禁止送入模型')
            if mode=='ocr_llm_live':response=extract_live(doc,kind,lambda x:write(folder/'model_checkpoint.json',x),progress)
            else:
                text=mock(doc,kind,scenario);write(folder/'mock_raw.json',{'text':text,'notice':'明确模拟'});payload=json.loads(text)
                response={'mode':'mock','status':'completed','payload':payload,'validation':validate(payload,doc,kind),'new_api_calls':0,'notice':'模拟输出，不是模型推理'}
                if not response['validation']['valid']:response['status']='failed'
            write(folder/'model.json',response)
            if response['status']=='failed':raise ValueError('模型格式、业务或证据校验失败；原响应已保存')
            payload=response['payload'];info['new_api_calls']=response['new_api_calls']
            write(folder/'conflicts.json',{'status':'needs_review' if mode=='ocr_llm_live' else 'not_comparable','rule':candidate,'model':payload,'resolution':None})
        before=payload;payload,repairs,pending=same_value(payload,doc,kind);payload,source_changes,extra_refs,extra_pending,semantics=source_process(payload,doc,kind);write(folder/'source_processing.json',{'source_program_changes':source_changes,'reference_repairs':extra_refs,'pending':extra_pending,'semantics':semantics,'notice':'程序按原文修订，不计作原始模型正确'});write(folder/'reference_repairs.json',{'original_candidate':before,'same_value_repairs':repairs,'pending':pending,'business_values_unchanged':True});check=validate(payload,doc,kind);write(folder/'validation.json',check)
        if not check['valid']:raise ValueError('候选字段校验失败：'+'；'.join(check['errors'][:8]))
        result={'document':{'announcement_id':aid,'listed_company':meta.get('sec_name'),'title':meta['title'],'doc_type':kind,'scope_label':payload['scope_label'],'scope_reason':payload['scope_reason']},
           'events':payload['events'],'source_sha256':doc['source_sha256'],'fields':fields(kind),'field_labels':LABELS,
           'reviewer':'百炼真实调用' if mode=='ocr_llm_live' else '模拟模型' if mode=='ocr_llm' else '保守规则候选',
           'revision':1,'saved_at':now(),'workflow_status':'模拟流程通过/未抽取' if mode=='ocr_llm' else '开发候选待人工复核',
           'processing':{'mode':mode,'prompt_version':PROMPT,'review_flags':check['review_flags'],'not_independent_accuracy':True,'table_structure_version':doc['multitype_structure']['version'],'source_program_changes':source_changes,'business_semantics':semantics,'cross_page_links':doc['multitype_structure']['links'],'rejected_links':doc['multitype_structure']['rejected_links'],'chunk_plan':read(folder/'chunk_plan.json')}}
        write(folder/'result.json',result);write(folder/'export.json',{'fields':fields(kind),'documents':[result]})
        progress('导出JSON和Excel');from .export_v1420 import excel;excel(folder)
        info.update(status='partial_failure' if doc['status']!='parsed' else 'completed',event_count=len(payload['events']),cache_hit=doc['cache_hit'])
    except Exception as exc:info.update(status='failed',error=f'{type(exc).__name__}: {exc}')
    info.update(finished_at=now(),elapsed_seconds=round(time.monotonic()-start,3));write(folder/'run.json',info);return info
