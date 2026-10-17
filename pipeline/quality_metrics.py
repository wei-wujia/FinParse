"""Read-only source checks. No OCR, inference, annotation or ledger mutations."""
import io,json,math,sqlite3,threading
from collections import Counter
from contextlib import closing
from datetime import date,datetime
from pathlib import Path
import jsonschema
from .common import ROOT,read,write,fingerprint,now,VERSION as APP_VERSION
from .verified_files import read
from .verified_files import sha
from .type_specs import fields,LABELS,schema as typed_schema
from .model import schema as pledge_schema

VERSION='quality-metrics-input-cache-2'
MODES=('rules','ocr_rules','ocr_llm_live')
TERMINAL=('completed','quality_failed','partial_failure','failed','blocked','interrupted','cancelled')
NOTICE='独立抽取质量尚未评测；工程检查通过不代表业务抽取正确。'
LOCK=threading.RLock()
DEFINITIONS={
 'processing':'每份公告取最新非模拟运行，再按类型和模式筛选；处理完成数/已结束运行数。质量未通过、部分失败、失败、受阻、中断及取消均保留。未运行及处理中不进入分母。',
 'structure':'独立检查最终候选的字段完整性、类型、枚举、数值范围、ISO日期和空值原因。不能证明数值换算、交易语义或事件覆盖正确；不采用流程默认valid=true。',
 'evidence':'非空业务字段为分母；每条引用的区块、页码、坐标及逐字引文必须有效，且PDF与解析来源哈希一致。缺失引用计失败。空值及零事件不产生通过计数；OCR引文匹配不证明图片识别正确。',
 'retrieval':'冻结的训练来源18题开发检索检查，非独立抽取评测；跨公告前5片段命中预期公告，公告内前10命中预期页面及区块。',
 'runtime':'筛选后每份公告最新已结束非模拟运行的耗时中位数及解析缓存命中率，按模式分别统计。缓存不代表新增推理。',
 'usage':'两套本地历史账本的全部已记录请求，不随公告/模式筛选；生成式、向量、重排序分开。仅统计明确实际用量，未知及不确定发送单列，不是实时余额或账单。',
 'issues':'原问题记录按其原状态分组，不自动关闭旧问题；没有结构化解决标记时不猜测已解决数量。'
}

def metric(n,d):return {'numerator':n,'denominator':d,'rate':n/d if d else None}
def finite(v):return type(v) in (int,float) and math.isfinite(v)
def select_latest(rows,ids):
    latest={};excluded=Counter();errors=[]
    for row in rows:
        aid=row.get('announcement_id')
        if aid not in ids:excluded['outside_corpus']+=1;continue
        if row.get('mode')=='ocr_llm' or row.get('is_mock'):excluded['mock']+=1;continue
        if row.get('mode') not in MODES:excluded['unsupported_mode']+=1;continue
        try:t=datetime.fromisoformat(row['started_at'].replace('Z','+00:00')).timestamp()
        except (KeyError,ValueError,TypeError):errors.append({'run_id':row.get('run_id'),'reason':'运行开始时间缺失或无效，无法选择最新运行'});continue
        key=(t,str(row.get('run_id','')))
        if aid not in latest or key>latest[aid][0]:latest[aid]=(key,row)
    excluded['older_runs']=sum(1 for r in rows if r.get('announcement_id') in ids and r.get('mode') in MODES and not r.get('is_mock'))-len(latest)-len(errors)
    return {a:v[1] for a,v in latest.items()},dict(excluded),errors

def inspect_payload(payload,doc,kind,source_ok=True):
    """No modification/repair. Only check declared fields and literal references."""
    contract=pledge_schema() if kind=='pledge' else typed_schema(kind)
    props=contract['properties']['events']['items']['properties'];errors=[];details=[];nonempty=passed=nulls=0
    def err(path,message):errors.append({'path':path,'reason':message})
    if not isinstance(payload,dict) or not isinstance(payload.get('events'),list):
        return {'checkable':False,'structure_passed':None,'structure_errors':[{'path':'events','reason':'未生成有效最终事件列表'}],'evidence':metric(0,0),'null_fields':0,'field_checks':[],'zero_events':False}
    if payload.get('scope_label') not in contract['properties']['scope_label']['enum']:err('scope_label','范围标签缺失或不符合枚举')
    if not isinstance(payload.get('scope_reason'),str) or not payload['scope_reason'].strip():err('scope_reason','范围理由缺失')
    pages={};blocks={};duplicates=set();invalid_blocks=set();invalid_pages=set()
    for p in doc.get('pages',[]):
        pn=p.get('page')
        if type(pn)!=int or pn<1 or pn in pages:invalid_pages.add(pn)
        pages[pn]=p
        for b in p.get('blocks',[]):
            bid=b.get('block_id')
            if bid in blocks:duplicates.add(bid)
            if type(b.get('page'))!=int or b.get('page')!=pn:invalid_blocks.add(bid)
            blocks[bid]=b
    records=set()
    for i,event in enumerate(payload['events']):
        root=f'events[{i}]'
        if not isinstance(event,dict):err(root,'事件不是对象');continue
        rid=event.get('record_id');rid=rid if isinstance(rid,str) else None
        if not rid or rid in records:err(root+'.record_id','事件ID缺失或重复')
        if rid:records.add(rid)
        reasons=event.get('null_reasons');evidence=event.get('evidence')
        if not isinstance(reasons,dict):reasons={};err(root+'.null_reasons','空值原因对象缺失')
        if not isinstance(evidence,dict):evidence={};err(root+'.evidence','证据对象缺失')
        for f in fields(kind):
            path=root+'.'+f;value=event.get(f)
            if f not in event:err(path,'业务字段缺失')
            if f not in reasons:err(path+'.null_reason','空值原因条目缺失')
            try:jsonschema.Draft202012Validator(props[f]).validate(value)
            except jsonschema.ValidationError as ex:err(path,ex.message)
            if type(value) in (int,float) and not math.isfinite(value):err(path,'数值不是有限数')
            if isinstance(value,str) and not value.strip():err(path,'不能使用空字符串作为业务值')
            if value is not None and (f.endswith('_date') or f in ('date_start','date_end')):
                try:
                    if not isinstance(value,str) or len(value)!=10 or date.fromisoformat(value).isoformat()!=value:raise ValueError()
                except (ValueError,TypeError):err(path,'日期必须为有效YYYY-MM-DD；9999年只检查公历格式，不裁定业务含义')
            reason=reasons.get(f)
            if value is None:
                nulls+=1
                if not isinstance(reason,str) or reason.strip() in ('','未知','不适用','同上','未披露','待复核'):err(path+'.null_reason','缺少具体空值原因')
                continue
            if reason is not None:err(path+'.null_reason','非空字段仍带有空值原因')
            nonempty+=1;ev=evidence.get(f);bad=[]
            if not source_ok:bad.append('PDF/解析来源完整性未核实')
            if not isinstance(ev,dict):ev={};bad.append('字段证据缺失')
            ids=ev.get('block_ids');quotes=ev.get('quotes');pns=ev.get('page')
            if not isinstance(ids,list) or not ids or any(not isinstance(x,str) for x in ids):bad.append('区块引用为空或格式错误');ids=[]
            if not isinstance(quotes,list) or not quotes or any(not isinstance(x,str) or not x.strip() for x in quotes):bad.append('逐字引文为空或格式错误');quotes=[]
            if not isinstance(pns,list) or not pns or any(type(x)!=int or x not in pages for x in pns):bad.append('证据页码为空、无效或超范围');pns=[]
            if len(ids)!=len(quotes):bad.append('引文与区块不能逐一对应')
            source_pages=[]
            for j,bid in enumerate(ids):
                b=blocks.get(bid)
                if not b or bid in duplicates:bad.append('区块不存在或ID重复：'+bid);continue
                if bid in invalid_blocks or b.get('page') in invalid_pages:bad.append('区块与所属页不符或源页码非法：'+bid)
                pn=b.get('page');source_pages.append(pn);p=pages.get(pn)
                if not p:bad.append('区块所属页不存在：'+bid);continue
                if j>=len(quotes) or quotes[j] not in b.get('text',''):bad.append('引文不是引用区块的逐字原文：'+bid)
                box=b.get('bbox');w=p.get('width');h=p.get('height')
                if not isinstance(box,list) or len(box)!=4 or not all(finite(x) for x in box) or not finite(w) or not finite(h) or not (0<=box[0]<box[2]<=w and 0<=box[1]<box[3]<=h):bad.append('坐标无效或超出页面：'+bid)
                if pn not in pns:bad.append('遗漏引用区块所属页：'+bid)
            if set(pns)!=set(source_pages):bad.append('声明页码与引用区块页面不一致')
            ok=not bad;passed+=int(ok)
            details.append({'event_id':rid,'event_index':i,'field':f,'valid':ok,'pages':pns,'block_ids':ids,'reasons':bad,'source':'literal_source_check'})
    if all(isinstance(e,dict) and isinstance(e.get('null_reasons'),dict) and isinstance(e.get('evidence'),dict) and all(f in e for f in e['null_reasons']) for e in payload['events']):
        from .model_protocol import protocol_issues
        for issue in protocol_issues(payload):err(issue.get('record_id','scope')+'.'+issue.get('field',issue['code']),issue['message'])
    return {'checkable':True,'structure_passed':not errors,'structure_errors':errors,'evidence':metric(passed,nonempty),'null_fields':nulls,'field_checks':details,'zero_events':not payload['events'],'event_count':len(payload['events'])}

def check_run(root,meta,row,module_hashes=None):
    from .source_cache import session
    with session():return _check_run(root,meta,row,module_hashes)

def _check_run(root,meta,row,module_hashes=None):
    rid=row.get('run_id','');folder=(root/'runs'/rid).resolve()
    base={'announcement_id':meta['announcement_id'],'doc_type':meta['doc_type'],'title':meta.get('title'),'company':meta.get('sec_name'),'run_id':rid,'mode':row['mode'],'status':row.get('status'),'elapsed_seconds':row.get('elapsed_seconds'),'cache_hit':row.get('cache_hit'),'stage':'final'}
    try:
        if folder.parent!=(root/'runs').resolve():raise ValueError('运行ID路径非法')
        result_path=folder/'result.json';parse_path=folder/'parsed.json';pdf=(root/'data/pdfs'/meta['filename']).resolve()
        if pdf.parent!=(root/'data/pdfs').resolve():raise ValueError('PDF路径非法')
        from .dependencies import declaration
        from .stage_quality import effective_status
        if module_hashes is None:
            from .dependencies import hashes as code_hashes
            module_hashes=code_hashes(root,domain="validation")
        hashes={p.relative_to(root).as_posix():sha(p) for p in (result_path,parse_path,pdf)}
        hashes.update(module_hashes)
        key=fingerprint({'version':VERSION,'kind':meta['doc_type'],'expected_pdf':meta['sha256'],'inputs':hashes,'run_metadata':row});cache=root/'quality/cache'/f'{key}.json'
        if cache.is_file():audit=read(cache);base['check_cache']='hash_cache'
        else:
            result=read(result_path);doc=read(parse_path)
            if result['document']['announcement_id']!=meta['announcement_id'] or doc['document']['announcement_id']!=meta['announcement_id']:raise ValueError('公告ID与运行原文不符')
            if result['document'].get('doc_type','pledge')!=meta['doc_type']:raise ValueError('公告类型与冻结清单不符')
            source_ok=hashes['data/pdfs/'+meta['filename']].lower()==meta['sha256'].lower()==doc.get('source_sha256','').lower()==result.get('source_sha256','').lower()
            payload=(result.get('stages',{}).get('final') or {}).get('payload')
            audit=inspect_payload(payload,doc,meta['doc_type'],source_ok)
            from .business_gate import check as business
            from .reliability import inspect as reliability
            audit['business']=business(payload,doc,meta['doc_type'],source_trace=result.get('stages',{}).get('final',{}).get('source_trace',result.get('source_trace',[])))
            audit['parse_reliability']=reliability(doc)
            if row.get('mode')=='ocr_llm_live' or result.get('processing',{}).get('requires_semantic_recheck'):
                from .stage_quality import audit_stages
                stage=audit_stages(result,doc,root,stage_names=('final',),input_code_hashes=module_hashes)['stages'].get('final',{})
                audit['semantic_stage_status']=stage.get('status','not_checkable')
                audit['model_semantic_errors']=stage.get('errors_by_category',{})
            audit.update(input_hashes=hashes,check_key=key,checked_at=now(),source_verified=source_ok)
            if not source_ok:audit['source_error']='原文、解析和结果PDF哈希不一致'
            from .failure_triage import build as triage
            current_errors=list(audit.get('structure_errors',[]))+list(audit.get('business',{}).get('errors',[]))
            current_errors += [error for errors in audit.get('model_semantic_errors',{}).values() for error in errors]
            audit['failure_triage']=triage(row,{'errors':current_errors},doc,(result.get('stages',{}).get('final') or {}).get('payload'))
            audit['processing_origin']=row.get('processing_origin')
            audit['replay_of']=row.get('replay_of')
            audit['source_run_status']=row.get('source_run_status')
            write(cache,audit);base['check_cache']='new_offline_check'
        base.update(audit)
        base['original_run_status']=row.get('status');base['status']=effective_status(row.get('status'),audit);base['status_basis']='当前离线门禁复检；不改写原运行记录'
    except Exception as ex:base.update(checkable=False,structure_passed=None,structure_errors=[],evidence=metric(0,0),field_checks=[],null_fields=0,zero_events=False,check_error=f'{type(ex).__name__}: {ex}')
    return base

def ledger_summary(path,pool):
    if not path.is_file():return {'pool':pool,'available':False,'reason':'账本不存在','models':[]}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            cols={x[1] for x in db.execute('pragma table_info(requests)')}
            if pool=='generative':rows=db.execute('select model,state,count(*),sum(actual_tokens),sum(actual_tokens is null),sum(case when actual_tokens is null then reserved_tokens else 0 end) from requests group by model,state').fetchall()
            else:rows=db.execute('select pool,model,state,count(*),sum(actual_tokens),sum(actual_tokens is null) from requests group by pool,model,state').fetchall()
        models=[]
        for row in rows:
            if pool=='generative':m,s,n,t,u,res=row;p=pool
            else:p,m,s,n,t,u=row;res=None
            models.append({'pool':p,'model':m,'state':s,'requests':n,'known_actual_tokens':t if t is not None else 0,'unknown_usage_requests':u,'uncertain_requests':n if s in ('uncertain','sending','failed_or_uncertain') else 0,'unsettled_reserved_tokens':res})
        return {'pool':pool,'available':True,'scope':'本地全部历史记录，不随页面筛选','models':models,'requests':sum(x['requests'] for x in models),'known_actual_tokens':sum(x['known_actual_tokens'] for x in models),'unknown_usage_requests':sum(x['unknown_usage_requests'] for x in models),'uncertain_requests':sum(x['uncertain_requests'] for x in models)}
    except Exception as ex:return {'pool':pool,'available':False,'reason':str(ex),'models':[]}

def retrieval_report(root):
    try:
        path=root/'reports/retrieval-acceptance.json';report=read(path);frozen=read(root/'provenance/retrieval-question-freeze.json');qpath=root/'config/retrieval-questions.json';questions=read(qpath)['questions']
        if sha(qpath)!=frozen['sha256'] or report['question_sha256']!=frozen['sha256']:raise ValueError('检索问题冻结哈希不匹配')
        # The checked frozen corpus has exactly 12 cross-document and 6 evidence questions.
        if len(questions)!=18 or frozen['questions']!=18 or Counter(q['category'] for q in questions)!=Counter({'cross_document':12,'within_document':6}):raise ValueError('冻结题量变更')
        scores={}
        for name in ('keyword','fusion','rerank'):
            v=report['scores'][name];a=v['cross_document_top5'];b=v['within_document_page_block_top10']
            if type(a)!=int or not 0<=a<=12 or type(b)!=int or not 0<=b<=6:raise ValueError('检索计数越界')
            scores[name]={'announcement_top5':metric(a,12),'page_block_top10':metric(b,6)}
        return {'available':True,'scope':'31份训练公告的18题冻结开发检查；不随页面筛选','scores':scores,'checked_at':report.get('completed_at',report['time']),'question_sha256':frozen['sha256'],'report_sha256':sha(path),'question_count':18,'independent_accuracy':None}
    except Exception as ex:return {'available':False,'reason':str(ex),'scores':{},'independent_accuracy':None}

def summary(doc_type='',mode='',root=None):
    root=Path(root or ROOT)
    if doc_type not in ('','pledge','bid','equity') or mode not in ('',*MODES):raise ValueError('无效类型或处理模式')
    with LOCK:
        corpus=read(root/'config/retrieval-corpus.json')
        if corpus.get('split')!='train' or corpus.get('answers_used') is not False:raise ValueError('仅允许冻结训练开发范围')
        metas=corpus['documents'];ids={m['announcement_id'] for m in metas};rows=[];scan_errors=[]
        if len(ids)!=31 or len(metas)!=31:raise ValueError('开发范围必须为31份唯一公告')
        for p in (root/'runs').glob('*/run.json'):
            try:rows.append(read(p))
            except Exception as ex:scan_errors.append({'source':p.relative_to(root).as_posix(),'reason':str(ex)})
        latest,excluded,selection_errors=select_latest(rows,ids);documents=[];unrun=filtered=0
        from .dependencies import hashes as code_hashes
        module_hashes=code_hashes(root,domain="validation")
        for meta in metas:
            if doc_type and meta['doc_type']!=doc_type:continue
            row=latest.get(meta['announcement_id'])
            if mode and (not row or row['mode']!=mode):filtered+=1;continue
            if not row:
                unrun+=1;documents.append({'announcement_id':meta['announcement_id'],'doc_type':meta['doc_type'],'title':meta.get('title'),'status':'not_run','checkable':False,'check_error':'暂无非模拟运行','evidence':metric(0,0)});continue
            documents.append(check_run(root,meta,row,module_hashes))
        status=Counter(d['status'] for d in documents);ended=sum(n for s,n in status.items() if s in TERMINAL)
        checked=[d for d in documents if d.get('checkable')];evalid=sum(d['evidence']['numerator'] for d in checked);total=sum(d['evidence']['denominator'] for d in checked)
        runtime=[]
        for m in MODES:
            ds=[d for d in documents if d.get('mode')==m and d['status'] in TERMINAL];times=sorted(d['elapsed_seconds'] for d in ds if finite(d.get('elapsed_seconds')) and d['elapsed_seconds']>=0);n=len(times)
            known=[d for d in ds if type(d.get('cache_hit'))==bool]
            runtime.append({'mode':m,'ended_runs':len(ds),'elapsed_samples':n,'elapsed_median_seconds':(times[(n-1)//2]+times[n//2])/2 if n else None,'missing_elapsed':len(ds)-n,'parse_cache':metric(sum(d['cache_hit'] for d in known),len(known)),'missing_cache_status':len(ds)-len(known)})
        hist=read(root/'history/index.json')['documents'];hist_selected=[h for h in hist if h['announcement_id'] in ids and (not doc_type or h['doc_type']==doc_type)]
        from .release_status import issues as current_issues
        issues=current_issues(root,run_rows=rows);issue_rows=issues.get('items',[])
        errors=scan_errors+selection_errors+[{'announcement_id':d['announcement_id'],'reason':d['check_error']} for d in documents if d.get('check_error') and d['status']!='not_run']
        result={'version':APP_VERSION,'metric_version':VERSION,'generated_at':now(),'filters':{'doc_type':doc_type,'mode':mode},'scope':{'corpus_documents':31,'pdf_pages':134,'split':'train','selected_documents':len(documents),'selection':'每公告最新非模拟运行；选择后再筛选模式','filtered_mode_or_unrun':filtered},'notice':NOTICE,'independent_accuracy':None,'definitions':DEFINITIONS,'processing':{'completed':metric(status['completed'],ended),'status_counts':dict(status),'ended_runs':ended,'not_run':unrun,'excluded_runs':excluded,'historical_AI_documents':len(hist_selected)},'structure':{'passed':metric(sum(d['structure_passed'] for d in checked),len(checked)),'uncheckable':len(documents)-len(checked),'error_count':sum(len(d['structure_errors']) for d in checked)},'evidence':{'valid':metric(evalid,total),'null_fields':sum(d['null_fields'] for d in checked),'zero_event_documents':sum(d['zero_events'] for d in checked),'source_unverified_documents':sum(not d.get('source_verified',False) for d in checked)},'runtime':runtime,'usage':{'generative':ledger_summary(root/'runs/free_token_ledger.sqlite','generative'),'retrieval':ledger_summary(root/'retrieval/usage.sqlite','retrieval')},'retrieval':retrieval_report(root),'issues':{'version':issues.get('version'),'items':issue_rows,'status_counts':dict(Counter(i['status'] for i in issue_rows)),'scope':'全局问题记录，不随模式筛选'},'documents':documents,'check_exceptions':errors,'new_real_API_requests':0}
        result['release_status']=issues['current_summary']
        result['current_projection']=issues['current_projection']
        result['field_labels']=LABELS
        reference=root/'reports/review-integration-v165.json'
        result['AI_source_reviews']=read(reference) if reference.exists() else {'source_review_documents':0,'source_events':0,'notice':'尚无已接入AI原页复核候选'}
        result['business_checks']={'checked_documents':sum('business' in d for d in checked),'errors':sum(len(d.get('business',{}).get('errors',[])) for d in checked),'parse_incomplete_documents':sum(not d.get('parse_reliability',{}).get('valid',True) for d in checked),'notice':'按原文交易锚点、计划界限及累计口径检查；不是独立准确率'}
        snapshot={k:v for k,v in result.items() if k!='generated_at'}
        snapshot['release_status']={k:v for k,v in result['release_status'].items() if k!='generated_at'}
        # Cache provenance changes on the first read without changing the check.
        snapshot['documents']=[{k:v for k,v in d.items() if k!='check_cache'} for d in result['documents']]
        result['snapshot_id']=fingerprint(snapshot);return result

def export_xlsx(data):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill,Alignment
    wb=Workbook();ws=wb.active;ws.title='指标与口径';ws.append(['指标','分子','分母','比例','口径'])
    projection=data.get('current_projection',{})
    current_sheet=wb.create_sheet('当前状态投影');current_sheet.append(['投影ID','范围','阶段','版本','时间','公告数','事件数','状态','原报告'])
    for g in projection.get('groups',{}).values():
        current_sheet.append([projection.get('projection_id'),g.get('scope'),g.get('stage'),g.get('version'),g.get('recorded_at'),g.get('documents'),g.get('events'),json.dumps(g.get('status_counts'),ensure_ascii=False),g.get('source')])
    issue_sheet=wb.create_sheet('压力批待处理定位');issue_sheet.append(['公告','运行','字段','记录ID','页码','源锚点','定位性质','候选','原因','下一步','审阅入口'])
    for row in projection.get('pending_stress',[]):
        for item in row.get('issues',[]):issue_sheet.append([row['announcement_id'],row['run_id'],item.get('field'),item.get('record_id'),str(item.get('pages',[])),','.join(item.get('source_ids',[])),item.get('location_basis'),json.dumps(item.get('current_candidates',[]),ensure_ascii=False),item.get('reason'),item.get('next_action'),item.get('review_url')])
    follow_sheet=wb.create_sheet('补证核查');follow_sheet.append(['公告','核查时间','决定','结论','下一步','自动采纳为字段证据','材料','原始链接','存档SHA256'])
    for row in projection.get('pending_stress',[]):
        follow=row.get('follow_up') or {}
        for source in follow.get('sources',[]):follow_sheet.append([row['announcement_id'],follow.get('checked_at'),follow.get('decision'),follow.get('conclusion'),follow.get('next_action'),follow.get('accepted_as_field_evidence'),source.get('title'),source.get('url'),source.get('sha256')])
    stages_sheet=wb.create_sheet('模型阶段记录');stages_sheet.append(['范围','原报告','版本','时间','阶段','检查状态','公告数'])
    for group in projection.get('groups',{}).values():
        for stage,counts in group.get('stage_status_counts',{}).items():
            for status,count in counts.items():stages_sheet.append([group.get('scope'),group.get('source'),group.get('version'),group.get('recorded_at'),stage,status,count])
    for key,item in [('processing',data['processing']['completed']),('structure',data['structure']['passed']),('evidence',data['evidence']['valid'])]:ws.append([key,item['numerator'],item['denominator'],item['rate'],data['definitions'][key]])
    for mode,values in data['retrieval']['scores'].items():
        for key,item in values.items():ws.append(['开发检索:'+mode+':'+key,item['numerator'],item['denominator'],item['rate'],data['definitions']['retrieval']])
    ws.append(['独立抽取质量',None,None,None,data['notice']]);ws.append(['统计时间',data['generated_at']]);ws.append(['筛选',json.dumps(data['filters'],ensure_ascii=False)])
    ds=wb.create_sheet('逐公告检查');ds.append(['公告ID','类型','运行ID','模式','状态','结构可检查','结构通过','有效证据字段','非空字段','异常或结构错误'])
    fs=wb.create_sheet('逐字段引用');fs.append(['公告ID','运行ID','事件ID','字段','引用有效','页码','区块','原因'])
    for d in data['documents']:
        ds.append([d['announcement_id'],d['doc_type'],d.get('run_id'),d.get('mode'),d['status'],d.get('checkable'),d.get('structure_passed'),d['evidence']['numerator'],d['evidence']['denominator'],json.dumps(d.get('structure_errors',d.get('check_error')),ensure_ascii=False)[:30000]])
        for f in d.get('field_checks',[]):fs.append([d['announcement_id'],d.get('run_id'),f.get('event_id'),f['field'],f['valid'],json.dumps(f['pages']),json.dumps(f['block_ids']),json.dumps(f['reasons'],ensure_ascii=False)])
    raw=wb.create_sheet('完整JSON');raw.append(['序号','按序连接回读']);text=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    for i in range(0,len(text),24000):raw.append([i//24000,text[i:i+24000]])
    for sheet in wb:
        sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
        for c in sheet[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='193953')
        for row in sheet:
            for c in row:
                if c.data_type=='f':c.data_type='s'
                c.alignment=Alignment(vertical='top',wrap_text=True)
        for col in range(1,sheet.max_column+1):sheet.column_dimensions[__import__('openpyxl').utils.get_column_letter(col)].width=28 if col<sheet.max_column else 65
    output=io.BytesIO();wb.save(output);return output.getvalue()

