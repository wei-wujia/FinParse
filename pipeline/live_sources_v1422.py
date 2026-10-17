"""Upload-compatible bounded live extraction with durable receipts and source stages."""
import copy,json,re
from .common import ROOT,CONFIG,read,write,sha,fingerprint,now,load_document
from .prepared_acceptance import exclusive,no_secrets
from .free_model_pool import FreeModelRouter
from .source_chunks import plan,merge,public_plan
from .multitype_structure import enrich
from .multitype_refs import expand
from .equity_model import build_patch,coverage
from .model_source_context import build as build_current
from .limited_patch import apply
from .equity_sources import source_process,same_value,completeness,normalize_plan_anchors
from .type_specs import fields
from .source_quality import check
VERSION='v1422-live-source-1'

def validate(p,d,k):
    v=check(p,d,k);v['errors']+=completeness(p,d);v['valid']=not v['errors'];return v

def extract(doc,kind,checkpoint,progress):
    if kind!='equity':
        from .multitype_chunks_v1422 import extract as extract_live
        return extract_live(doc,kind,checkpoint,progress)
    meta,_=load_document(doc['document']['announcement_id'])
    if meta['split']=='test_candidate':raise PermissionError('封存候选不进入开发模型')
    cfg=copy.deepcopy(CONFIG['llm'])
    if not cfg.get('enabled') or cfg.get('mode')!='live':raise PermissionError('真实调用保持关闭，须通过限定批次配置')
    cfg.update(free_only=True,max_retries=0,enforce_local_reservation_limit=False,compact_transport=True,timeout_seconds=180,max_output_tokens=12000)
    doc=enrich(doc,kind);rs=plan(doc,kind,build_current,cfg['max_input_tokens'],cfg)
    if len(rs)>8:raise ValueError('单份超过8块，需要单独限定工程批次；不自动扩大')
    code={n:sha(ROOT/'pipeline'/n) for n in ('equity_sources.py','equity_model.py','live_equity_v1420.py','type_specs.py','source_chunks.py','source_quality.py','model_source_context.py','model_sources.py','bid_proofs.py')}
    key=fingerprint({'source':doc['source_sha256'],'parsed':doc,'requests':[{k:r[k] for k in ('messages','response_format')} for r in rs],'code':code,'max_output':12000,'pool':read(ROOT/'config/免费模型顺序_v1414.json')})
    folder=ROOT/'cache/equity_live_v1420'/key[:24];logs=[];router=FreeModelRouter(read(ROOT/'config/免费模型顺序_v1414.json'),cfg,max_calls=len(rs)*3+3,event=lambda e:logs.append(e))
    before_calls=0;audits=[];limited_used=False
    def receive(path,msgs,rf):
        attempt=path.with_name('attempt.json')
        if path.exists():progress('读取已保存模型响应');return read(path)['response']
        if attempt.exists():raise PermissionError('已有失败/不确定发送记录，禁止恢复时重复请求')
        write(attempt,{'time':now(),'status':'in_flight'});write(path.with_name('request.json'),{'messages':msgs,'response_format':rf,'source_only':True})
        try:
            output=router.call(msgs,rf);write(path,{'time':now(),'origin':'live_bailian','response':no_secrets(output)});write(attempt,{'status':'received','request_id':output['request_id']});return output
        except Exception as exc:write(attempt,{'status':'failed_or_uncertain','error':no_secrets({'error':str(exc)})['error']});raise
    with exclusive(folder):
        write(folder/'plan.json',public_plan(rs))
        for r in rs:
            progress(f'股权变动第{r["part"]}/{r["parts"]}块，原文抽取与源约束')
            pf=folder/f'part-{r["part"]}';response=receive(pf/'received.json',r['messages'],r['response_format'])
            try:raw,trace=expand(json.loads(response['text']),r['document'],kind,r['wire'],r['aliases'])
            except Exception as exc:
                result={'mode':'live','status':'failed','payload':None,'validation':{'valid':False,'errors':[str(exc)]},'new_api_calls':router.calls,'cache_key':key,'notice':'原始响应已保存，结构非法不当成功'};write(folder/'validated.json',result);return result
            ref,ref_changes,pending=same_value(raw,doc,kind);processed,changes,more,pending2,semantics=source_process(ref,doc,kind);v=validate(processed,doc,kind)
            limited=None
            if not v['valid'] and not limited_used:
                targets=[]
                for e in processed['events']:
                    es=validate({**processed,'events':[e]},doc,kind)['errors'];names=[f for f in fields(kind) if any(re.search(r'(?:^|/)'+re.escape(f)+r':',x) for x in es)]
                    if names:targets.append({'record_id':e['record_id'],'field_names':names,'errors':es})
                if targets and sum(len(t['field_names']) for t in targets)<=24:
                    limited_used=True;msgs,wire,aliases=build_patch(r['document'],kind,targets,trace);rf={'type':'json_schema','json_schema':{'name':'equity_patch_v1420','strict':True,'schema':wire}}
                    receipt=receive(pf/'limited/received.json',msgs,rf)
                    try:
                        fresh,model_changes=apply(json.loads(receipt['text']),processed,r['document'],wire,aliases)
                        final,sc,rc,pe,ss=source_process(fresh,doc,kind);fv=validate(final,doc,kind)
                        limited={'raw_payload':fresh,'raw_validation':validate(fresh,doc,kind),'model_value_changes':model_changes,'source_program_changes':sc,'validation':fv}
                        processed=final;changes+=sc;ref_changes+=rc;semantics+=ss;v=fv
                    except Exception as exc:limited={'status':'invalid_patch','error':str(exc),'applied':False}
            audits.append({'part':r['part'],'raw_payload':raw,'raw_validation':validate(raw,doc,kind),'reference_only_payload':ref,'reference_only_validation':validate(ref,doc,kind),
                           'reference_repaired_payload':processed,'reference_repaired_validation':v,'source_trace':trace,'same_value_reference_changes':ref_changes+more,'source_program_changes':changes,'processing_semantics':semantics,'limited_response':limited})
            checkpoint({'cache_key':key,'completed_parts':len(audits),'parts':len(rs),'new_api_calls':router.calls})
        payload,trace=merge([(a['reference_repaired_payload'],a['source_trace']) for a in audits]);trace,anchor_changes=normalize_plan_anchors(payload,trace,doc)
        ca=[]
        for a in audits:
            prefix=f'part{a["part"]}-';ca.append({**a,'source_trace':[t for t in trace if t['record_id'].startswith(prefix)]})
        cv=coverage(doc,kind,rs,ca);v=validate(payload,doc,kind);v['errors']+=cv['errors'];v['valid']=not v['errors']
        result={'mode':'live','status':'completed' if v['valid'] else 'failed','payload':payload,'validation':v,'part_audits':audits,'source_trace':trace,'anchor_repairs':anchor_changes,
                 'coverage':cv,'new_api_calls':router.calls,'cache_key':key,'prompt_version':VERSION,'not_independent_accuracy':True,'program_changes_not_raw_model_scores':True,'request_events':logs}
        write(folder/'validated.json',result);return result
