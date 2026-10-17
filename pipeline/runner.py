import argparse
import copy
import time
import uuid
from .common import ROOT, FIELDS, now, read, write, load_document
from .parser import parse
from . import model
import baseline_v111

MODES=('rules','ocr_rules','ocr_llm','ocr_llm_live')

def live_preflight(aid):
    from .provider import BailianClient
    load_document(aid,training_only=True)
    policy=ROOT/'config/真实验收范围_v1.3.6.json'
    if not policy.exists():policy=ROOT/'config/真实验收范围_v1.3.5.json'
    if not policy.exists() or aid not in read(policy)['ids']:raise PermissionError('真实验收仅限本版冻结训练公告')
    gate=BailianClient().preflight()
    if not gate['ready']: raise PermissionError('；'.join(gate['reasons']))
    attempted={read(p)['announcement_id'] for p in (ROOT/'runs').glob('*/run.json')
               if read(p).get('live_api')}
    if aid not in attempted and len(attempted)>=10: raise PermissionError('真实试跑最多10份训练公告')
    return gate

def run(aid, mode='ocr_llm', scenario='valid', progress=lambda message:None, resume_from=None, retry_pages=None, cache_namespace=None):
    if mode not in MODES: raise ValueError('未知处理模式')
    live=mode=='ocr_llm_live'
    if live: live_preflight(aid)
    else: load_document(aid)
    run_id=now().replace(':','').replace('.','')+'-'+uuid.uuid4().hex[:8]
    folder=ROOT/'runs'/run_id; folder.mkdir(parents=True)
    info={'run_id':run_id,'announcement_id':aid,'mode':mode,'started_at':now(),'status':'running','live_api':live}
    write(folder/'run.json',info); start=time.monotonic()
    try:
        doc=parse(aid,mode!='rules',progress,retry_pages=retry_pages,cache_namespace=cache_namespace)
        from .table_graph import enrich
        doc=enrich(doc);write(folder/'parsed.json',doc);write(folder/'table_structure.json',doc['table_structure'])
        info['retry_pages']=retry_pages
        if mode in ('ocr_llm','ocr_llm_live') and doc['status']!='parsed':
            raise ValueError('必需 OCR 区域解析失败，禁止将不完整原文送入模型')
        progress('运行冻结规则基线')
        rules=baseline_v111.extract(doc); write(folder/'rules.json',rules)
        result=copy.deepcopy(rules)
        if mode!='rules':
            from .structure import extract as adapted_extract
            result,links=adapted_extract(doc)
            write(folder/'ocr_rules.json',result); write(folder/'cross_page_links.json',links)
        if mode in ('ocr_llm','ocr_llm_live'):
            progress('调用百炼真实模型' if live else '验证模拟模型响应（没有真实API调用）')
            response=model.extract(doc,scenario,live=live,resume_from=resume_from,
                                   checkpoint=lambda state:write(folder/'model_checkpoint.json',state))
            if live and response.get('status')=='failed' and response.get('payload'):
                write(folder/'model_before_identity_stage.json',response)
                from .identity_stage import refine
                try:response=refine(response,doc,checkpoint=lambda state:write(folder/'identity_checkpoint.json',state))
                except Exception as exc:response['identity_error']=f'{type(exc).__name__}: {exc}'
            write(folder/'model.json',response)
            if live and response.get('mode')=='live_partitioned':info['mode']='ocr_llm_live_partitioned'
            if live: write(folder/'evidence_review_queue.json',{'validation':response.get('validation'),'fields':response.get('field_audit',[]),'normalizations':response.get('normalizations',[]),'reference_repairs':response.get('reference_repairs',[]),'repair_error':response.get('repair_error'),'resolution':None})
            if live:
                info['new_api_calls']=response.get('new_api_calls',0 if response.get('cache_hit') else len(response.get('responses',[]))-response.get('reused_response_count',0))
                info['source_run_id']=response.get('source_run_id') or resume_from
            if response['status']=='failed':
                info['free_tier_exhausted']=response.get('free_tier_exhausted',False)
                raise ValueError(response.get('error','模型输出未通过校验'))
            result['events']=response['payload']['events']
            result['document']['scope_label']=response['payload']['scope_label']
            result['processing']={'mode':response.get('mode','live') if live else 'mock',
                                  'model':response.get('model'),'usage':response.get('usage'),
                                  'cache_hit':response.get('cache_hit',False),
                                  'source_run_id':response.get('source_run_id'),
                                  'normalizations':response.get('normalizations',[]),
                                  'notice':response.get('notice','真实模型输出，待人工复核') if live else response['notice'],
                                  'identity_stage_request_id':response.get('identity_response',{}).get('request_id')}
            if live:
                from .evaluate import align, equal
                pairs,left,right=align(rules['events'],result['events'])
                differences=[]
                for i,j in pairs:
                    for f in FIELDS:
                        a,b=rules['events'][i].get(f),result['events'][j].get(f)
                        if not equal(a,b): differences.append({'rule_event':i,'model_event':j,'field':f,'rule':a,'model':b})
                write(folder/'conflicts.json',{'status':'needs_review','paired':pairs,
                      'unmatched_rule':left,'unmatched_model':right,'field_differences':differences,
                      'resolution':None})
            else:
                write(folder/'conflicts.json',{'status':'not_comparable','reason':'模拟数据不与规则做语义优劣裁定','rules_event_count':len(rules['events'])})
        reviewer='百炼真实调用' if live else '模拟模型' if mode=='ocr_llm' else '冻结规则'
        workflow='部分解析失败：本结果不完整，待复核' if doc['status']=='partial_failure' else '真实模型结果待复核' if live else '模拟流程通过/未抽取' if mode=='ocr_llm' else '待复核'
        result.update(source_sha256=doc['source_sha256'],reviewer=reviewer,
                      revision=1,saved_at=now(),workflow_status=workflow)
        result['ocr_review_flags']=[{'page':p['page'],'flags':p['review_flags'],
            'low_confidence_blocks':[b['block_id'] for b in p['blocks'] if b.get('source')=='ocr' and (b.get('confidence') is None or b['confidence']<.85)]}
            for p in doc['pages'] if p['parse_status'] in ('ocr','failed','partial_failure','ocr_required')]
        write(folder/'result.json',result)
        write(folder/'export.json',{'fields':FIELDS,'documents':[result]})
        progress('导出JSON和Excel')
        from .export import excel
        excel(folder)
        zero_event_conflict=live and not result['events'] and bool(rules['events'])
        if zero_event_conflict: info['zero_event_conflict']='模型零事件，冻结规则有事件，须人工复核'
        info.update(status='partial_failure' if doc['status']=='partial_failure' else 'needs_review' if zero_event_conflict else 'completed',
                    event_count=len(result['events']),parser_key=doc['parser_key'],cache_hit=doc['cache_hit'])
    except Exception as exc:
        info.update(status='failed',error=f'{type(exc).__name__}: {exc}')
    info.update(finished_at=now(),elapsed_seconds=round(time.monotonic()-start,3))
    write(folder/'run.json',info); return info

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--id'); p.add_argument('--pilot',action='store_true'); p.add_argument('--mode',default='ocr_llm',choices=MODES); p.add_argument('--resume-run'); args=p.parse_args()
    ids=read(ROOT/'config/工程样本10份.json') if args.pilot else [args.id]
    for aid in ids:
        info=run(aid,args.mode,progress=lambda s:print(s,flush=True),resume_from=args.resume_run)
        print(info,flush=True)
        if args.mode=='ocr_llm_live' and info['status']!='completed': break
