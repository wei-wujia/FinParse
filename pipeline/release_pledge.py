"""Pledge source refs through the same durable free-only model pool."""
import copy,json
import jsonschema
from .common import ROOT,write,read,sha,fingerprint,FIELDS
from .model_pool import CapabilityRouter
from .live_extraction import config
from .model_refs import build_requests,expand
from .model import validate
from .evidence_audit import audit,HARD_FAILURES
from .evidence_links import repair
from .release_io import exclusive
from .gates import combine as gates

def check(p,doc,focus_ids=None):
    if focus_ids is not None:
        # Keep complete cross-page evidence, but require coverage only for this
        # request's physical rows. Whole-document checks never pass focus_ids.
        focus=set(focus_ids)
        structure=doc.get('table_structure',{})
        selected=[r for r in structure.get('transactions',[]) if r['anchor'] in focus]
        doc={**doc,'table_structure':{**structure,'transactions':selected}}
    v=validate(p,doc,partial=True)
    if not v['valid']:return v
    for e in p['events']:
        for f in FIELDS:
            if e[f] is not None and e['null_reasons'][f] is not None:v['errors'].append(e['record_id']+'/'+f+': 非空值空值原因须为null')
            if e[f] is None and e['evidence'][f]['block_ids']:v['errors'].append(e['record_id']+'/'+f+': 空值不得携带肯定字段引文')
    field_audit=audit(p,doc)
    v['errors'] += [f"{x.get('record_id')}/{x.get('field')}: {x.get('outcome')}" for x in field_audit if x.get('outcome') in HARD_FAILURES]
    v['valid']=not v['errors'];v['field_audit']=field_audit;return gates(v,p,doc,'pledge')

def extract(doc,progress=lambda s:None):
    from .pledge_requests import prepare
    doc,requests=prepare(doc);cfg=config();cfg['max_input_tokens']=180000;cfg['receipt_source_sha256']=doc['source_sha256']
    pool=read(ROOT/'config/免费模型顺序_v1425.json')
    from .dependencies import hashes
    code=hashes()
    key=fingerprint({'source':doc['source_sha256'],'requests':[{k:r[k] for k in ('messages','response_format')} for r in requests],'pool':pool})
    receipt_folder=ROOT/'cache/model_receipts/pledge'/key
    folder=ROOT/'quality/model-rechecks'/fingerprint(code)/key;router=CapabilityRouter(pool,cfg,max_calls=6*len(requests));parts=[]
    def receive(p,messages,fmt):
        p=receipt_folder/p.relative_to(folder)
        clean={'messages':messages,'response_format':fmt,'source_only':True}
        if (p/'request.json').exists():
            if read(p/'request.json')!=clean:raise ValueError('实际请求变化，拒绝借用收件')
        else:write(p/'request.json',clean)
        if (p/'received.json').exists():
            prior=getattr(router,'confirmed_only',False);router.confirmed_only=True
            try:return router.call(messages,fmt)
            finally:router.confirmed_only=prior
        if (p/'attempt.json').exists():raise PermissionError('发送状态不确定；保留预留，不盲目重发')
        write(p/'attempt.json',{'state':'sending'})
        try:
            r=router.call(messages,fmt);write(p/'received.json',r);write(p/'attempt.json',{'state':'received','request_id':r['request_id']});return r
        except Exception as ex:write(p/'attempt.json',{'state':'failed_or_uncertain','error':str(ex)});raise
    def expand_response(r,part):
        raw=json.loads(r['text']);jsonschema.Draft202012Validator(part['response_format']['json_schema']['schema']).validate(raw)
        mapped=copy.deepcopy(raw);protocol_errors=[]
        if raw['events'] and raw['scope_label']=='相关但非目标公告':protocol_errors.append('范围与事件列表矛盾：股份质押交易为目标公告；非目标必须零事件')
        for e in mapped['events']:
            reasons={};evidence_refs={}
            for f in FIELDS:
                item=e[f];e[f]=item['value'];reasons[f]=item['null_reason'];evidence_refs[f]=item['refs']
            e['null_reasons']=reasons;e['evidence_refs']=evidence_refs
            for f in FIELDS:
                value=e[f];reason=e['null_reasons'][f];refs=e['evidence_refs'][f]
                if value is None and (not isinstance(reason,str) or not reason.strip() or refs):protocol_errors.append(f'{f}: 空值原因/引用协议错误')
                if value is not None and (reason is not None or not refs):protocol_errors.append(f'{f}: 非空值原因/引用协议错误')
            e['transaction_anchor']=part['reference_map'][e['transaction_anchor']]
            for f in FIELDS:e['evidence_refs'][f]=[part['reference_map'][i] for i in e['evidence_refs'][f]]
        if protocol_errors:raise ValueError('；'.join(protocol_errors))
        p=expand(mapped,doc);v=check(p,doc,part['focus_ids']);rp,changes=repair(p,doc);rv=check(rp,doc,part['focus_ids'])
        return {'raw':p,'raw_validation':v,'reference':rp,'reference_validation':rv,'changes':changes,'anchors':[e['transaction_anchor'] for e in mapped['events']]}
    with exclusive(receipt_folder):
        for part in requests:
            progress(f'股权质押：真实模型分块{part["part"]}/{part["parts"]}')
            pf=folder/f'part-{part["part"]}';response=receive(pf,part['messages'],part['response_format'])
            try:a=expand_response(response,part)
            except Exception as ex:a={'raw':None,'reference':None,'reference_validation':{'valid':False,'errors':[str(ex)]},'anchors':[]}
            a['request_id']=response['request_id'];a['final']=a['reference'];a['validation']=a['reference_validation']
            from .business_program import apply as source_business
            program,program_changes,pending=source_business(a['final'],doc,'pledge')
            program_validation=check(program,doc,part['focus_ids']) if program else a['validation']
            if not program_validation['valid']:
                messages=copy.deepcopy(part['messages']);messages.append({'role':'user','content':'仅依据前述原文，修复以下格式、证据或业务约束错误一次。不得输入其他标注答案，不得猜测。'+json.dumps(program_validation['errors'],ensure_ascii=False)})
                repaired=receive(pf/'model-repair',messages,part['response_format'])
                try:
                    fresh=expand_response(repaired,part);a['model_repair']=fresh;a['final']=fresh['reference'];a['validation']=fresh['reference_validation'];a['anchors']=fresh['anchors']
                except Exception as ex:a['model_repair']={'error':str(ex)};a['validation']={'valid':False,'errors':[str(ex)]}
            program,program_changes,pending=source_business(a['final'],doc,'pledge')
            program_validation=check(program,doc,part['focus_ids']) if program else a['validation']
            a.update(source_program=program,source_program_changes=program_changes,source_program_pending=pending,source_program_validation=program_validation,focus_ids=part['focus_ids'])
            write(pf/'audit.json',a);parts.append(a)
        payloads=[a['source_program'] for a in parts if a['source_program'] is not None]
        anchors=[x for a in parts for x in a['anchors']]
        # Recheck the final merged payload instead of carrying failed checks
        # from an earlier, subsequently repaired candidate into its status.
        errors=[x for a in parts if a['source_program'] is None for x in a['source_program_validation']['errors']]
        if len(anchors)!=len(set(anchors)):errors.append('跨块重复交易锚点，不合并原表独立重复行')
        p=copy.deepcopy(payloads[0]) if payloads else None
        if p:
            p['events']=[e for item in payloads for e in item['events']]
            for i,e in enumerate(p['events'],1):e['record_id']=doc['document']['announcement_id']+'-event-'+str(i)
            if len(payloads)>1:
                p['scope_label']='目标公告' if p['events'] else '待复核'
                p['scope_reason']='；'.join(dict.fromkeys(x['scope_reason'] for x in payloads))
            errors+=check(p,doc)['errors']
        v={'valid':not errors and len(payloads)==len(requests),'errors':list(dict.fromkeys(errors))}
        result={'payload':p,'status':'completed' if v['valid'] else 'quality_failed','validation':v,'part_audits':parts,'new_api_calls':router.calls,'cache_key':key,'planned_parts':len(requests),'origin':'live_bailian','business_quality_accepted':False}
        write(folder/'validated.json',result);return result
