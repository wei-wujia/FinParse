"""Mechanical annotation audit; no model, label comparison or sealed tuning."""
import collections, json, math
import jsonschema
from .common import ROOT, read, sha
from .type_specs import fields, schema

ANN='annotations/v1.0.2_2026-10-03'
PLACEHOLDERS={'未知','不详','暂无','N/A','NA','null',''}

def verify_evidence(ev, doc):
    errors=[]; refs=[]
    index={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    if not isinstance(ev,dict):return ['证据格式错误'],[]
    for bid in ev.get('block_ids',[]):
        if bid not in index: errors.append('引用区块不存在:'+bid)
        else: refs.append(index[bid])
    if not refs: errors.append('未提供真实区块')
    if set(ev.get('page',[])) != {b['page'] for b in refs}:errors.append('引用页码与区块不匹配')
    quotes=ev.get('quotes',[])
    if not quotes or any(not isinstance(q,str) or not q.strip() or not any(q in b['text'] for b in refs) for q in quotes):errors.append('引文并非原区块连续原文')
    pages={p['page']:p for p in doc['pages']}
    for b in refs:
        box=b.get('bbox');page=pages.get(b['page'])
        if (not isinstance(box,(list,tuple)) or len(box)!=4 or any(not isinstance(n,(int,float)) or not math.isfinite(n) for n in box)):
            errors.append('区块坐标缺失或无效');continue
        if not page or box[0]>box[2] or box[1]>box[3] or min(box)<-1 or box[2]>page['width']+1 or box[3]>page['height']+1:errors.append('区块坐标超出页面')
    return errors,refs

def audit_result(meta,result,doc):
    kind=meta['doc_type']; aid=meta['announcement_id'];issues=[];missing=[];locators=[]
    payload={'scope_label':result['document']['scope_label'],'scope_reason':result['document']['scope_reason'],'events':result['events']}
    for err in jsonschema.Draft202012Validator(schema(kind)).iter_errors(payload):issues.append({'category':'schema','reason':err.message,'path':list(err.path)})
    if doc.get('source_sha256')!=meta['sha256'] or result.get('source_sha256')!=meta['sha256']:issues.append({'category':'source_hash','reason':'解析或标注来源哈希不符'})
    ids=[]
    for i,e in enumerate(result['events']):
        eid=f'{kind}:{aid}:{e.get("record_id",i)}';ids.append(e.get('record_id'))
        for f in fields(kind):
            value=e.get(f);reason=e.get('null_reasons',{}).get(f)
            if value is None:
                missing.append({'event_id':eid,'field':f,'reason':reason})
                if not isinstance(reason,str) or reason.strip() in PLACEHOLDERS:issues.append({'category':'null_reason','event_id':eid,'field':f,'reason':'空值缺少具体原因'})
                continue
            if isinstance(value,str) and not value.strip():issues.append({'category':'empty_value','event_id':eid,'field':f,'reason':'非空值使用空字符串'})
            errors,refs=verify_evidence(e.get('evidence',{}).get(f),doc)
            for error in errors:issues.append({'category':'field_evidence','event_id':eid,'field':f,'reason':error})
            locators.append({'event_id':eid,'original_record_id':e.get('record_id'),'field':f,'value':value,'pages':sorted({b['page'] for b in refs}),'blocks':[{'block_id':b['block_id'],'page':b['page'],'bbox':b.get('bbox'),'text':b['text'],'source':b.get('source','native')} for b in refs],'quotes':e.get('evidence',{}).get(f,{}).get('quotes',[])})
    if len(ids)!=len(set(ids)):issues.append({'category':'event_id','reason':'同公告重复事件ID'})
    # Image placeholders cannot count as source quotations. Retain an explicit
    # parsing gap rather than fabricating text to force scope evidence to pass.
    scope_ok=False
    for ev in result['document'].get('scope_evidence',[]):
        if ev.get('block_ids') is not None:normalized=ev
        else:normalized={'block_ids':[ev.get('block_id','')],'page':[ev.get('page')],'quotes':[ev.get('quote','')]}
        errors,_=verify_evidence(normalized,doc)
        if not errors:scope_ok=True
    if not scope_ok:issues.append({'category':'scope_evidence','reason':'范围缺少真实文本区块证据；图片定位占位不算引文'})
    pending=[]
    for p in doc['pages']:
        required=[r for r in p.get('regions',[]) if r.get('status') not in ('completed','success','cached','recognized')]
        if p.get('parse_status') in ('ocr_required','failed','partial_failure') or required:
            pending.append({'page':p['page'],'parse_status':p.get('parse_status'),'image':p.get('image'),'regions':[{'bbox':r.get('bbox'),'status':r.get('status'),'reason':r.get('reason')} for r in required]})
    return {'announcement_id':aid,'doc_type':kind,'split':meta['split'],'issues':issues,'missing_fields':missing,'evidence_locators':locators,'pending_pages':pending,'event_count':len(result['events']),'quality_status':'解析待完成' if pending else '证据检查待处理' if issues else '离线草稿待业务复核','scope_label':result['document']['scope_label'],'human_annotation_complete':False}

def excel_check(folder):
    import openpyxl
    payload=read(folder/'export.json');wb=openpyxl.load_workbook(folder/'result.xlsx',read_only=True,data_only=False)
    try:
        parts=collections.defaultdict(list)
        for aid,seq,text in list(wb['完整记录'].values)[1:]:parts[str(aid)].append((seq,text or ''))
        actual={a:json.loads(''.join(t for _,t in sorted(p))) for a,p in parts.items()}
        docs=payload['documents'];expected={d['document']['announcement_id']:d for d in docs}
        if actual!=expected:raise ValueError('完整记录JSON回读不一致')
        # Verify visible values as well, not only a hidden/raw JSON worksheet.
        expected_fields={(d['document']['announcement_id'],e['record_id'],f):(e[f],e['null_reasons'].get(f) or e.get('review_notes',{}).get(f) or '') for d in docs for e in d['events'] for f in payload['fields']}
        seen={}
        for row in list(wb['事件字段'].values)[1:]:
            key=(str(row[0]),row[1],row[4]);seen[key]=(row[5],row[6] or '')
        if seen!=expected_fields:raise ValueError('可见事件字段表与JSON值/空值原因不一致')
        return {'documents':len(docs),'raw_json_equal':True,'visible_fields_equal':True}
    finally:wb.close()

def split_check(rows):
    companies=collections.defaultdict(set);hashes=collections.defaultdict(set);chains=collections.defaultdict(set)
    for r in rows:
        companies[(r['doc_type'],r['split'])].add(r['sec_code']);hashes[r['sha256']].add(r['split']);chains[r.get('correction_chain_id') or r['sec_code']].add(r['split'])
    leaks=[]
    for kind in ('bid','equity'):
        for a,b in (('train','validation'),('train','test_candidate'),('validation','test_candidate')):
            overlap=companies[(kind,a)]&companies[(kind,b)]
            if overlap:leaks.append({'kind':kind,'splits':[a,b],'companies':sorted(overlap)})
    # Cross-type reuse is reported separately without silently changing the
    # user's existing split. It matters for a future joint-system benchmark.
    global_codes=collections.defaultdict(set)
    for r in rows:global_codes[r['sec_code']].add(r['split'])
    return {'within_type_company_leaks':leaks,'global_company_mixed_splits':{c:sorted(s) for c,s in global_codes.items() if len(s)>1},'content_split_leaks':{h:sorted(s) for h,s in hashes.items() if len(s)>1},'correction_chain_policy':'同公司整组隔离；公司级检查是更正链的保守上界','counts':{f'{k}:{s}':sum(r['doc_type']==k and r['split']==s for r in rows) for k in ('bid','equity') for s in ('train','validation','test_candidate')}}
