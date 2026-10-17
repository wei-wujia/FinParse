"""Import immutable AI source reviews as reference runs, never as model scores.

Only this explicit administrative importer reads review answers. Automatic
parsing, extraction, model prompts and business gates do not import this module.
"""
import copy
from collections import Counter
from .common import ROOT,read,write,sha,now
from .multitype import blank_event
from .type_specs import fields,LABELS
from .release_export import excel,roundtrip
from .quality_metrics import inspect_payload

def build():
    decisions=read(ROOT/'reviews/v163/scope-decisions.json')
    nulls=read(ROOT/'reviews/v163/null-decisions.json');records=[]
    for d in decisions:
        aid=d['announcement_id'];kind=d['doc_type'];src=ROOT/'reviews/v163/inputs'/aid
        doc=read(src/'parsed.json');old=read(src/'result.json')
        if sha(src/'parsed.json')!=d['source_parsed_sha256']:raise ValueError('复核解析来源发生变化：'+aid)
        from .release_guard import eligible
        _,pdf=eligible(aid)
        if sha(pdf)!=d['pdf_sha256']:raise ValueError('复核PDF发生变化：'+aid)
        blocks={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
        events=[];trace=[]
        for n,se in enumerate(d['source_events'],1):
            e=blank_event(kind,'ai-source-'+se['source_event_key'])
            e['source_event_key']=se['source_event_key'];e['qualifiers']={}
            for f,item in se['fields'].items():
                if f not in fields(kind):continue
                refs=item['evidence']
                for r in refs:
                    b=blocks.get(r['block_id'])
                    if not b or b['page']!=r['page'] or b['bbox']!=r['bbox'] or r['quote'] not in b['text']:raise ValueError('复核证据不匹配：'+aid+':'+f)
                e[f]=item['value'];e['null_reasons'][f]=None
                e['evidence'][f]={'page':sorted({r['page'] for r in refs}),'block_ids':[r['block_id'] for r in refs],'quotes':[r['quote'] for r in refs],'table_location':'AI逐原页复核来源；不计独立标注','status':'AI原页复核候选'}
                if item.get('qualifier'):e['qualifiers'][f]=item['qualifier']
            # Type/status decisions are taken from the saved review context;
            # otherwise retain an explicit unresolved value, not a title guess.
            for f,key in [('event_type','event_type'),('event_status','equity_status' if kind=='equity' else 'bid_status')]:
                v=d['context'].get(key)
                if v is None and f=='event_type' and kind=='bid':v='候选中标' if d['context'].get('bid_status')=='候选' else None
                if v is not None:
                    refs=se['anchor']['evidence'];e[f]=v;e['null_reasons'][f]=None
                    e['evidence'][f]={'page':sorted({r['page'] for r in refs}),'block_ids':[r['block_id'] for r in refs],'quotes':[r['quote'] for r in refs],'table_location':'复核裁定上下文','status':'AI复核裁定；非原始模型输出'}
            # Every remaining null has the inherited classification and exact
            # explanation. Multiplicity prevents an old row being a new label.
            for f in fields(kind):
                if e[f] is not None:continue
                ns=[r for r in nulls if r['announcement_id']==aid and r['field']==f]
                reasons=list(dict.fromkeys(r['decision_reason'] for r in ns))
                e['null_reasons'][f]='；'.join(reasons) if reasons else '逐页复核未形成该独立事件的确定字段值；保留空值，不能从旧占位事件迁移'
            trace.append({'record_id':e['record_id'],'anchor':se['anchor'],'origin':'v1.6.3 AI逐页复核','context':d['context'],'not_human_gold':True})
            events.append(e)
        payload={'scope_label':d['reviewed_scope'],'scope_reason':d['reason'],'events':events}
        stages=copy.deepcopy(old.get('stages',{}))
        if not stages:stages={'original_candidate':{'payload':{'scope_label':old['document'].get('scope_label','待复核'),'scope_reason':old['document'].get('scope_reason','旧候选'),'events':old.get('events',[])},'origin':'不可变旧自动输出'}}
        check=inspect_payload(payload,doc,kind,True)
        stages['ai_source_review']={'payload':payload,'origin':'AI逐字段原页复核；非真人双人标注、非独立准确率','validation':check,'review_source_sha256':sha(ROOT/'reviews/v163/scope-decisions.json')}
        result={**copy.deepcopy(old),'document':{**old['document'],'doc_type':kind,'scope_label':d['reviewed_scope'],'scope_reason':d['reason']},'events':events,'stages':stages,'fields':fields(kind),'field_labels':LABELS,'source_trace':trace,'saved_at':now(),'reviewer':'AI原页业务核验','workflow_status':'AI复核候选已接入；真人双人标注未完成','processing':{'mode':'ai_source_review','reference_only':True,'not_independent_accuracy':True,'validation':check,'inherited_null_classifications':dict(Counter(r['category'] for r in nulls if r['announcement_id']==aid))}}
        rid='ai-source-v165-'+aid;folder=ROOT/'runs'/rid;folder.mkdir(parents=True,exist_ok=True)
        if (folder/'run.json').exists():
            existing=read(folder/'run.json')
            records.append({'announcement_id':aid,'run_id':rid,'events':existing['event_count'],'structure_passed':check['structure_passed'],'evidence':check['evidence'],'source_parse_sha256':d['source_parsed_sha256'],'pdf_sha256':d['pdf_sha256']})
            continue # Immutable import, repeat-safe; keep report complete.
        write(folder/'parsed.json',doc);write(folder/'result.json',result);write(folder/'export.json',{'fields':fields(kind),'documents':[result]});excel(folder);rt=roundtrip(folder)
        info={'run_id':rid,'announcement_id':aid,'doc_type':kind,'mode':'ai_source_review','version':'1.6.5','status':'completed','is_reference':True,'reference_only':True,'started_at':now(),'event_count':len(events),'new_api_calls':0,'source_review_sha256':sha(ROOT/'reviews/v163/scope-decisions.json'),'export_roundtrip':rt,'notice':'参考成果接入完成，不是自动运行质量通过'}
        write(folder/'run.json',info);records.append({'announcement_id':aid,'run_id':rid,'events':len(events),'structure_passed':check['structure_passed'],'evidence':check['evidence'],'source_parse_sha256':d['source_parsed_sha256'],'pdf_sha256':d['pdf_sha256']})
    summary=read(ROOT/'reviews/v163/summary.json')
    for row in summary['safe_candidate_outputs']:
        if row['restored_fields']:
            aid=row['announcement_id'];candidate=read(ROOT/'reviews/v163/candidates'/f'{aid}.json')
            records.append(save_additional(aid,candidate['events'],'旧事件粒度可安全接入的字段补齐候选',candidate['document'].get('scope_label','目标公告'),row['restored_fields']))
    for aid,source_events in read(ROOT/'reviews/v163/extra-source-events.json').items():
        events=[]
        for se in source_events:
            e=blank_event('bid','ai-source-'+se['source_event_key']);e['source_event_key']=se['source_event_key'];e['temporal_scope']='历史合同背景；不是本次新增中标'
            for f,item in se['fields'].items():
                if f not in fields('bid'):continue
                refs=item['evidence'];e[f]=item['value'];e['null_reasons'][f]=None
                e['evidence'][f]={'page':sorted({r['page'] for r in refs}),'block_ids':[r['block_id'] for r in refs],'quotes':[r['quote'] for r in refs],'table_location':'AI历史合同逐行复核','status':'AI复核候选'}
            for f in fields('bid'):
                if e[f] is None:e['null_reasons'][f]='历史合同独立行未形成该字段的明确证据；不能用本次投资金额或邻行补值'
            events.append(e)
        records.append(save_additional(aid,events,'历史合同表独立行复核；不能计作本次新增中标','目标公告',0))
    report={'version':'1.6.5','generated_at':now(),'documents':records,'scope_review_documents':len(decisions),'scope_source_events':sum(len(d['source_events']) for d in decisions),'source_review_documents':len(records),'source_events':sum(r['events'] for r in records),'safe_restored_fields':sum(r.get('restored_fields',0) for r in records),'null_classifications':dict(Counter(r['category'] for r in nulls)),'new_real_API_requests':0,'notice':'复核候选独立阶段；原模型/引用修复/最终自动候选保持原貌。未独立评测。'}
    write(ROOT/'reports/review-integration-v165.json',report);return report

def save_additional(aid,events,reason,scope,restored):
    src=ROOT/'reviews/v163/inputs'/aid;doc=read(src/'parsed.json');old=read(src/'result.json');kind=old['document'].get('doc_type','pledge')
    from .release_guard import eligible
    _,pdf=eligible(aid)
    if sha(pdf)!=doc['source_sha256']:raise ValueError('原页输入哈希不匹配：'+aid)
    payload={'scope_label':scope,'scope_reason':reason,'events':events};check=inspect_payload(payload,doc,kind,True)
    if not check['structure_passed'] or check['evidence']['numerator']!=check['evidence']['denominator']:raise ValueError('补齐复核候选的结构或引用失败：'+aid)
    stages=copy.deepcopy(old.get('stages',{}));stages['ai_source_review']={'payload':payload,'origin':'AI逐原页复核；非原模型、非真人金标','validation':check}
    result={**copy.deepcopy(old),'events':events,'stages':stages,'saved_at':now(),'reviewer':'AI原页业务核验','workflow_status':'AI复核参考已接入；未独立评测','processing':{'mode':'ai_source_review','reference_only':True,'not_independent_accuracy':True,'validation':check},'review_origin':reason}
    result['document']={**old['document'],'scope_label':scope,'scope_reason':reason}
    rid='ai-source-v165-'+aid;folder=ROOT/'runs'/rid
    if not (folder/'run.json').exists():
        folder.mkdir(parents=True,exist_ok=True);write(folder/'parsed.json',doc);write(folder/'result.json',result);write(folder/'export.json',{'fields':fields(kind),'documents':[result]});excel(folder)
        write(folder/'run.json',{'run_id':rid,'announcement_id':aid,'doc_type':kind,'mode':'ai_source_review','version':'1.6.5','status':'completed','is_reference':True,'reference_only':True,'started_at':now(),'event_count':len(events),'new_api_calls':0,'export_roundtrip':roundtrip(folder),'notice':reason+'；参考接入不等于自动运行质量通过'})
    return {'announcement_id':aid,'run_id':rid,'events':len(events),'restored_fields':restored,'structure_passed':True,'evidence':check['evidence'],'source_parse_sha256':sha(src/'parsed.json'),'pdf_sha256':sha(pdf)}

if __name__=='__main__':print(build())
