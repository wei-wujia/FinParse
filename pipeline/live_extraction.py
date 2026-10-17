"""Durable, bounded real extraction and one limited source-only repair per part."""
import copy,json,re,time
import jsonschema
from .common import ROOT,CONFIG,read,write,sha,now,fingerprint,load_document
from .release_io import exclusive,no_secrets
from .model_pool import CapabilityRouter as FreeModelRouter
from .source_chunks import plan,public_plan,merge
from .model_coverage import coverage
from .model_protocol import VERSION,NOTES,check,repair,prepare_document,source_contract,constrain
from .atomic_protocol import build,expand,VERSION_ATOMIC
from .limited_patch import build as old_patch
from .type_specs import fields
from .multitype import set_field
from .source_review import blocks
from .gates import combine as gates,structural_retry_needed

def config():
    c=copy.deepcopy(CONFIG['llm']);c.update(enabled=True,mode='live',free_only=True,max_retries=0,enforce_local_reservation_limit=False,http_trust_env=False,compact_transport=True,timeout_seconds=120,max_output_tokens=10000)
    return c

def prepare(doc,kind,cfg=None):
    d=prepare_document(doc,kind);cfg=copy.deepcopy(cfg or config())
    if kind=='bid':cfg['chunk_max_events']=4
    def full_context_builder(part,k,focus=None):
        msgs,wire,aliases=build(part,k,focus)
        if k=='equity':
            request={'messages':msgs,'wire':wire,'response_format':{'type':'json_schema','json_schema':{'name':VERSION,'schema':wire,'strict':True}},'aliases':aliases,'focus_ids':focus or list(blocks(d))}
            request,policy=constrain(request,d);msgs=request['messages'];wire=request['wire']
            if policy['applied']:
                events=wire['properties']['events'];relation=wire['properties']['scope_basis']['properties']['focus_relation']
                if policy['focus_anchor_aliases']:
                    events['minItems']=len(policy['focus_anchor_aliases']);events['maxItems']=len(policy['focus_anchor_aliases']);relation['enum']=['current_trade','uncertain']
                else:relation['enum']=['no_current_trade','background_only','uncertain']
        return msgs,wire,aliases
    rs=plan(d,kind,full_context_builder,min(54000,cfg['max_input_tokens']),cfg)
    return d,rs

def audit(response,r,doc,kind):
    p=None;t=[];basis=None
    validation_doc={**doc,'chunk_focus_ids':r['focus_ids']}
    try:
        p,t,basis=expand(json.loads(response['text']),r['document'],kind,r['wire'],r['aliases'])
        rv=gates(check(p,validation_doc,kind,t,basis,partial=len(r['focus_ids'])<len(blocks(doc))),p,doc,kind,partial=len(r['focus_ids'])<len(blocks(doc)),trace=t)
        ref,changes=repair(p,doc,kind,t);v=gates(check(ref,validation_doc,kind,t,basis,partial=len(r['focus_ids'])<len(blocks(doc))),ref,doc,kind,partial=len(r['focus_ids'])<len(blocks(doc)),trace=t)
        return {'part':r['part'],'raw_payload':p,'raw_validation':rv,'reference_repaired_payload':ref,'reference_repaired_validation':v,'source_trace':t,'scope_basis':basis,'same_value_reference_changes':changes,'business_values_unchanged':True}
    except Exception as exc:
        s=str(exc)[:2000];category='business' if '项目行覆盖' in s or '重复交易' in s else 'evidence' if '证据' in s or '引用' in s else 'format'
        v={'valid':False,'errors':[s],'issues':[{'category':category,'code':'unexpandable_output','message':s}],'review_flags':[]}
        return {'part':r['part'],'raw_payload':p,'raw_validation':v,'reference_repaired_payload':None,'reference_repaired_validation':v,'source_trace':t,'scope_basis':basis,'same_value_reference_changes':[]}

def patch_request(a,r,doc,kind):
    p=a['reference_repaired_payload'];errors=a['reference_repaired_validation']['errors']
    if p is None or structural_retry_needed(a['reference_repaired_validation']):
        # Only structural/event-list failures require whole-part retry; never endlessly loop.
        msgs=copy.deepcopy(r['messages']);msgs.append({'role':'user','content':'本块第一次输出不能展开。仅根据上面的原文及以下错误重新输出一次。不是标注答案，不借其他公告信息。\n'+json.dumps(errors,ensure_ascii=False)})
        return {'mode':'structure_once','messages':msgs,'response_format':r['response_format'],'wire':r['wire'],'aliases':r['aliases']}
    from .model_guidance import selected_fields,attach,constrain_patch
    selected=selected_fields(p,a['reference_repaired_validation'],kind)
    scope_errors=[s for s in errors if re.search(r'范围|零事件|(?:^|/)(?:scope_label|scope_reason|scope_basis)[:.]',s,re.I)]
    if not selected and not scope_errors:return None
    msgs,wire,alias=old_patch(r['document'],kind,selected,a['source_trace'])
    for event in wire['properties'].values():
        for v in event['properties'].values():v['properties']['null_reason']={'type':['string','null']}
    rev={v:k for k,v in alias.items()}
    # Distinct object, never identified as an event nor permitted to insert/delete rows.
    scope_schema={'type':'object','properties':{'scope_label':r['wire']['properties']['scope_label'],'scope_reason':{'type':'string'},'scope_basis':r['wire']['properties']['scope_basis']},'required':['scope_label','scope_reason','scope_basis'],'additionalProperties':False}
    # Ref definitions in original scope Schema must use the patch's exact aliases.
    scope_schema['properties']['scope_basis']=copy.deepcopy(scope_schema['properties']['scope_basis'])
    scope_schema['properties']['scope_basis']['properties']['source_refs']['items']={'type':'string','enum':list(alias)}
    wire={'type':'object','properties':{'field_updates':wire,'scope_update':{'anyOf':[scope_schema,{'type':'null'}]} if scope_errors else {'type':'null'}},'required':['field_updates','scope_update'],'additionalProperties':False}
    msgs[0]['content']+='\n'+NOTES+'\n只修改field_updates指定字段；非空value的null_reason为null，空value写具体原因。scope_update只改范围说明，不增加删除事件。'
    data=json.loads(msgs[1]['content']);data['scope_errors']=scope_errors;data['source_contract']=source_contract(r['document'],kind)
    def translate(v):
        if isinstance(v,str):return rev.get(v,v)
        if isinstance(v,list):return [translate(x) for x in v]
        if isinstance(v,dict):return {k:translate(x) for k,x in v.items()}
        return v
    data['source_contract']=translate(data['source_contract']);msgs[1]['content']=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    msgs=attach(msgs,doc,kind,alias,r.get('focus_ids'))
    wire=constrain_patch(wire,doc,kind,alias,a['source_trace'],selected)
    return {'mode':'limited_fields_once','messages':msgs,'response_format':{'type':'json_schema','json_schema':{'name':'limited_v1425','strict':True,'schema':wire}},'wire':wire,'aliases':alias,'selected':selected}

def apply_patch(raw,p,basis,doc,request):
    jsonschema.Draft202012Validator(request['wire']).validate(raw);out=copy.deepcopy(p);changes=[];bs=blocks(doc);by={e['record_id']:e for e in out['events']}
    for eid,fs in raw['field_updates'].items():
        for f,v in fs.items():
            e=by[eid];value=v['value'];why=v['null_reason'];refs=v['evidence_refs']
            if value is None and (refs or not isinstance(why,str) or not why.strip() or '已有值' in why):raise ValueError('限定修复空值协议仍矛盾')
            if value is not None and (why is not None or not refs):raise ValueError('限定修复非空值协议仍矛盾')
            before={'value':e[f],'null_reason':e['null_reasons'][f],'evidence':copy.deepcopy(e['evidence'][f])}
            set_field(e,f,value,[bs[request['aliases'][a]] for a in refs]);e['null_reasons'][f]=why
            changes.append({'record_id':eid,'field':f,'before':before,'after':{'value':value,'null_reason':why,'evidence':copy.deepcopy(e['evidence'][f])},'origin':'真实模型限定字段修复','business_value_changed':before['value']!=value})
    if raw['scope_update']:
        s=raw['scope_update'];changes.append({'field':'scope','before':{'scope_label':p['scope_label'],'scope_reason':p['scope_reason'],'basis':basis},'after':s,'origin':'真实模型范围修复'})
        if out['events'] and s['scope_label']=='相关但非目标公告':raise ValueError('限定修复范围与保留事件列表矛盾；不能把非目标解释静默覆盖目标交易')
        out['scope_label']=s['scope_label'];out['scope_reason']=s['scope_reason'];basis=copy.deepcopy(s['scope_basis']);basis['source_ids']=[request['aliases'][a] for a in basis.pop('source_refs')]
    return out,basis,changes

def extract(doc,kind,checkpoint=lambda x:None,progress=lambda x:None,router=None,folder=None,requests=None):
    aid=doc['document']['announcement_id'];load_document(aid,training_only=True)
    cfg=config();cfg['receipt_source_sha256']=doc['source_sha256']
    if requests is None:doc,requests=prepare(doc,kind,cfg)
    from .dependencies import hashes as declared_hashes
    code=declared_hashes()
    key=fingerprint({'source':doc['source_sha256'],'requests':[{k:r[k] for k in ('messages','response_format')} for r in requests],'pool':read(ROOT/'config/免费模型顺序_v1425.json'),'max_output_tokens':cfg['max_output_tokens']})
    receipt_folder=(folder/'receipts') if folder is not None else ROOT/'cache/model_receipts/atomic'/key
    folder=(folder/'checks') if folder is not None else ROOT/'quality/model-rechecks'/fingerprint(code)/key
    router=router or FreeModelRouter(read(ROOT/'config/免费模型顺序_v1425.json'),cfg,max_calls=len(requests)*6)
    started=time.monotonic();audits=[];failures=[];transport_blocked=False;calls_before=router.calls
    def receipt_path(p):return receipt_folder/p.relative_to(folder)
    def receive(p,request):
        p=receipt_path(p)
        req=p.with_name('request.json');clean={k:request[k] for k in ('messages','response_format')};clean.update(source_only=True,protocol_version=VERSION_ATOMIC)
        if req.exists():
            assert read(req)==clean,'实际请求或代码变化，旧收件不得冒充新结果'
        else:write(req,clean)
        if p.exists():
            progress('校验并复用已确认原始响应；按当前规则复检')
            prior=getattr(router,'confirmed_only',False);router.confirmed_only=True
            try:return router.call(clean['messages'],clean['response_format'])
            finally:router.confirmed_only=prior
        attempt=p.with_name('attempt.json')
        if attempt.exists():raise PermissionError('已有失败或不确定发送记录，不盲目重复；有限传输重试已在首次请求内执行')
        write(attempt,{'time':now(),'status':'sending'})
        try:
            v=router.call(clean['messages'],clean['response_format']);write(p,{'time':now(),'origin':'live_bailian','response':no_secrets(v)});write(attempt,{'status':'received','request_id':v['request_id']});return v
        except Exception as exc:
            write(attempt,{'time':now(),'status':'failed_or_uncertain','error':no_secrets({'error':str(exc)})['error'],'request_id':getattr(exc,'request_id',None),'send_state':getattr(exc,'send_state',None),'automatic_retry_allowed':False});raise
    with exclusive(receipt_folder):
        write(folder/'plan.json',public_plan(requests));write(folder/'parsed.json',doc)
        for r in requests:
            validation_doc={**doc,'chunk_focus_ids':r['focus_ids']}
            progress(f'{aid} 分块{r["part"]}/{r["parts"]}');pf=folder/f'part-{r["part"]}'
            try:response=receive(pf/'received.json',r)
            except Exception as exc:failures.append(no_secrets({'error':str(exc)})['error']);transport_blocked=True;break
            a=audit(response,r,doc,kind);a.update(source_receipt=receipt_path(pf/'received.json').relative_to(ROOT).as_posix(),source_receipt_sha256=sha(receipt_path(pf/'received.json')))
            a['raw_source_trace']=copy.deepcopy(a['source_trace']);a['reference_source_trace']=copy.deepcopy(a['source_trace'])
            a['original_reference_validation']=copy.deepcopy(a['reference_repaired_validation']);a['final_payload']=a['reference_repaired_payload'];a['final_validation']=a['reference_repaired_validation'];a['final_scope_basis']=a['scope_basis']
            if not a['final_validation']['valid']:
                pr=patch_request(a,r,doc,kind)
                if pr:
                    try:
                        receipt=receive(pf/'model-repair/received.json',pr)
                        if pr['mode']=='structure_once':
                            fresh=audit(receipt,r,doc,kind);a['model_repair']=fresh;a['final_payload']=fresh['reference_repaired_payload'];a['final_validation']=fresh['reference_repaired_validation'];a['source_trace']=fresh['source_trace'];a['final_scope_basis']=fresh['scope_basis']
                        else:
                            p,b,changes=apply_patch(json.loads(receipt['text']),a['reference_repaired_payload'],a['scope_basis'],r['document'],pr)
                            raw_v=gates(check(p,validation_doc,kind,a['source_trace'],b,partial=len(requests)>1),p,doc,kind,partial=len(requests)>1,trace=a['source_trace']);ref,ref_changes=repair(p,doc,kind,a['source_trace']);fv=gates(check(ref,validation_doc,kind,a['source_trace'],b,partial=len(requests)>1),ref,doc,kind,partial=len(requests)>1,trace=a['source_trace'])
                            a['model_repair']={'raw_payload':p,'raw_validation':raw_v,'reference_repaired_payload':ref,'reference_repaired_validation':fv,'model_changes':changes,'same_value_reference_changes':ref_changes,'scope_basis':b};a['final_payload']=ref;a['final_validation']=fv;a['final_scope_basis']=b
                        a['model_repair'].update(mode=pr['mode'],source_receipt=receipt_path(pf/'model-repair/received.json').relative_to(ROOT).as_posix(),source_receipt_sha256=sha(receipt_path(pf/'model-repair/received.json')))
                    except Exception as exc:
                        from .provider import ModelApiError
                        if isinstance(exc,(ModelApiError,PermissionError)):transport_blocked=True
                        a['model_repair']={'status':'failed','error':no_secrets({'error':str(exc)})['error']};failures.append(a['model_repair']['error'])
            a['final_model_source_trace']=copy.deepcopy(a['source_trace'])
            from .field_semantics import normalize
            program,source_changes,source_observations=normalize(a['final_payload'],doc,kind,a['source_trace'])
            from .business_program import apply as source_business
            program,business_changes,business_pending=source_business(program,doc,kind,a['source_trace'])
            source_changes+=business_changes;source_observations+=business_pending
            if kind=='bid':
                from .bid_anchors import repair_trace
                a['source_trace'],anchor_changes=repair_trace(program,a['source_trace'],doc)
                source_changes+=anchor_changes
            program_validation=gates(check(program,validation_doc,kind,a['source_trace'],a['final_scope_basis'],partial=len(requests)>1),program,doc,kind,partial=len(requests)>1,trace=a['source_trace'])
            a.update(source_program_payload=program,source_program_changes=source_changes,source_observations=source_observations,source_program_validation=program_validation,program_changes_not_raw_model_scores=True)
            write(pf/'audit.json',a);audits.append(a);checkpoint({'announcement_id':aid,'completed_parts':len(audits),'parts':len(requests),'new_api_calls':router.calls-calls_before,'last_validation':program_validation})
    cv=coverage(doc,kind,requests,audits);p=None;model_payload=None;trace=[]
    if len(audits)==len(requests) and all(a['source_program_payload'] is not None for a in audits):
        try:
            model_payload,_=merge([(a['final_payload'],a['source_trace']) for a in audits])
            p,trace=merge([(a['source_program_payload'],a['source_trace']) for a in audits]);v=gates(check(p,doc,kind,trace),p,doc,kind,trace=trace)
        except Exception as exc:v={'valid':False,'errors':[str(exc)],'issues':[{'category':'business','code':'merge_failed','message':str(exc)}]}
    else:v=check(None,doc,kind)
    v['errors']=list(dict.fromkeys(v['errors']+cv['errors']+[s for a in audits for s in a['source_program_validation']['errors']]+failures));v['valid']=not v['errors']
    result={'version':'1.4.25','origin':'live_bailian','mode':'live','status':'completed' if v['valid'] else 'quality_failed','announcement_id':aid,'doc_type':kind,'payload':p,'model_payload':model_payload,'source_program_not_model_score':True,'source_trace':trace,'part_audits':audits,'validation':v,'coverage':cv,'planned_parts':len(requests),'received_parts':len(audits),'new_api_calls':router.calls-calls_before,'transport_blocked':transport_blocked,'elapsed_seconds':round(time.monotonic()-started,3),'source_path':str((folder/'parsed.json').relative_to(ROOT)),'business_quality_accepted':False,'independent_accuracy':False,'one_model_repair_per_part':True,'cache_key':key,'finished_at':now()}
    if kind in ('bid','equity') and not transport_blocked and len(audits)==len(requests):
        from .agreement_sources import views
        if True:
            from .rule_interface import replay
            result=replay(result,doc,kind)
            result.update(new_api_calls=router.calls-calls_before,no_new_model_inference=False,source_program_method='shared_source_semantic_processing')
    write(folder/'validated.json',result);return result
