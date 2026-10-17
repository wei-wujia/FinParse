"""Shared upload snapshots; original runs and fixed training metrics stay intact."""
import copy,io,json,statistics,threading
from collections import Counter
from pathlib import Path
from .common import ROOT,VERSION,read,write,now,fingerprint
from . import access_control as access,quality_metrics as metrics

LOCK=threading.RLock()
STATE_LOCK=threading.RLock()
STATES={}

def records(root=None):
    root=Path(root or ROOT)
    ids=access.upload_ids(root)
    # Read the active registry, never infer ownership from split=train.
    from .catalog import catalog
    return [d for d in catalog() if d['announcement_id'] in ids]

def runs(root=None,ownership=None):
    root=Path(root or ROOT)
    ownership=ownership if ownership is not None else access.ownership_snapshot(root)
    from .verified_files import read as cached_read
    rows=(cached_read(p) for p in (root/'runs').glob('*/run.json'))
    return [row for row in rows if access.run_scope(row,root,ownership=ownership)=='uploads']

def summary(doc_type='',mode='',root=None,*,_inputs=None):
    root=Path(root or ROOT)
    if doc_type not in ('','pledge','bid','equity') or mode not in ('',*metrics.MODES):raise ValueError('无效筛选')
    with LOCK:
        from . import jobs
        if _inputs is None:
            ownership=access.ownership_snapshot(root);metas=records(root);rows=runs(root,ownership);job_rows=jobs.list_jobs()
        else:ownership,metas,rows,job_rows=_inputs
        latest,excluded,errors=metrics.select_latest(rows,{d['announcement_id'] for d in metas})
        from .dependencies import hashes
        code=hashes(root,domain='validation');documents=[];filtered=0
        active_jobs={}
        upload_jobs=[job for job in job_rows if access.job_context(job,root,ownership=ownership)['scope']=='uploads']
        for job in reversed(upload_jobs):
            if job['status'] in ('queued','running'):
                for item in job['items']:
                    if item['status'] in ('queued','running'):active_jobs[item['announcement_id']]=item['status']
        for meta in metas:
            if doc_type and meta.get('doc_type')!=doc_type:continue
            row=latest.get(meta['announcement_id'])
            if mode and (not row or row['mode']!=mode):filtered+=1;continue
            base={'announcement_id':meta['announcement_id'],'doc_type':meta.get('doc_type'),'title':meta['title'],'company':meta.get('display_identity',{}).get('company') or meta.get('sec_name'),'status':'not_run','checkable':False,'evidence':metrics.metric(0,0)}
            if meta['announcement_id'] in active_jobs:
                documents.append({**base,'status':active_jobs[meta['announcement_id']]});continue
            if not row:documents.append(base);continue
            if row['status'] not in metrics.TERMINAL:
                documents.append({**base,**{k:row.get(k) for k in ('run_id','status','mode','started_at')},'original_run_status':row['status']});continue
            checked=metrics.check_run(root,meta,row,code)
            folder=root/'runs'/row['run_id']
            checked['artifacts']={'parsed':(folder/'parsed.json').is_file(),'result':(folder/'result.json').is_file()}
            if checked.get('check_error'):
                checked['availability']='missing_result' if not checked['artifacts']['result'] else 'uncheckable'
                if row['status'] in ('completed','quality_failed'):checked['status']='missing_result' if not checked['artifacts']['result'] else 'not_checkable'
            checked['original_run_status']=row.get('status');checked['run_error']=row.get('error')
            checked['started_at']=row.get('started_at');documents.append(checked)
        counts=Counter(d['status'] for d in documents);runtime=[]
        for mode_id in metrics.MODES:
            ended=[d for d in documents if d.get('mode')==mode_id and d['status'] in metrics.TERMINAL]
            times=[d['elapsed_seconds'] for d in ended if metrics.finite(d.get('elapsed_seconds')) and d['elapsed_seconds']>=0]
            known=[d for d in ended if type(d.get('cache_hit')) is bool]
            runtime.append({'mode':mode_id,'ended_runs':len(ended),'elapsed_samples':len(times),'elapsed_median_seconds':statistics.median(times) if times else None,'parse_cache':metrics.metric(sum(d['cache_hit'] for d in known),len(known))})
        ids={d['announcement_id'] for d in documents}
        history=[r for r in rows if r.get('announcement_id') in ids and (not mode or r.get('mode')==mode)]
        # Removed documents are absent from the overview, with accessible run history retained elsewhere.
        return {'version':VERSION,'generated_at':now(),'scope':{'namespace':'uploads','corpus_documents':len(metas),'selected_documents':len(documents),'filtered_mode_or_unrun':filtered},'filters':{'doc_type':doc_type,'mode':mode},'independent_accuracy':None,'new_real_API_requests':0,
            'documents':documents,'processing':{'status_counts':dict(counts),'excluded_runs':excluded,'completed':metrics.metric(counts['completed'],sum(v for k,v in counts.items() if k in metrics.TERMINAL))},
            'availability_counts':dict(Counter(d.get('availability') for d in documents if d.get('availability'))),
            'runtime':runtime,'usage':{'generative':metrics.ledger_summary(root/'runs/free_token_ledger.sqlite','generative'),'retrieval':metrics.ledger_summary(root/'retrieval/usage.sqlite','retrieval')},
            'history':sorted(history,key=lambda r:(r.get('started_at',''),r['run_id']),reverse=True),'tasks':[{'job_id':j['job_id'],'created_at':j['created_at'],'mode':j['mode'],'status':j['status'],'ids':[i['announcement_id'] for i in j['items']]} for j in upload_jobs if any(i['announcement_id'] in ids for i in j['items']) and (not mode or j['mode']==mode)],'check_exceptions':errors}

def view(doc_type='',mode='',root=None,refresh=True,*,background=False):
    if doc_type not in ('','pledge','bid','equity') or mode not in ('',*metrics.MODES):raise ValueError('无效筛选')
    if background:return background_view(doc_type,mode,root,refresh)
    root=Path(root or ROOT)
    with LOCK:
        ownership=access.ownership_snapshot(root);metas=records(root);rows=runs(root,ownership)
        files=[]
        for row in rows:
            for name in ('run.json','parsed.json','result.json'):
                path=root/'runs'/row['run_id']/name
                st=path.stat() if path.is_file() else None
                files.append((str(path),None if st is None else (st.st_size,st.st_mtime_ns,st.st_ctime_ns)))
        from .dependencies import hashes
        from . import jobs
        for meta in metas:
            path=root/'data/pdfs'/meta['filename'];st=path.stat() if path.is_file() else None
            files.append((str(path),None if st is None else (st.st_size,st.st_mtime_ns,st.st_ctime_ns)))
        code=hashes(root,domain='validation')
        from .common import sha
        code['pipeline/upload_quality.py']=sha(root/'pipeline/upload_quality.py')
        usage={'generative':metrics.ledger_summary(root/'runs/free_token_ledger.sqlite','generative'),'retrieval':metrics.ledger_summary(root/'retrieval/usage.sqlite','retrieval')}
        job_rows=jobs.list_jobs()
        key=fingerprint([metas,files,code,usage,[(j['job_id'],j.get('revision'),j['status'],j['items']) for j in job_rows if access.job_context(j,root,ownership=ownership)['scope']=='uploads'],[doc_type,mode]])
        current=root/'quality/uploads'/('current-'+fingerprint([doc_type,mode])+'.json')
        old=read(current) if current.is_file() else {}
        path=root/'quality/uploads/snapshots'/(old.get('record_id','missing')+'.json')
        record=None
        if old.get('input_key')==key and path.is_file():
            try:record=load_record(old['record_id'],doc_type,mode,root)
            except (OSError,ValueError,KeyError,TypeError):pass
        if record is not None:data=record['data']
        else:
            data=summary(doc_type,mode,root,_inputs=(ownership,metas,rows,job_rows))
            record={'record_id':fingerprint(data),'snapshot_version':VERSION,'checked_at':data['generated_at'],'data':data,'scope':'uploads'}
            write(root/'quality/uploads/snapshots'/(record['record_id']+'.json'),record)
            write(current,{'record_id':record['record_id'],'input_key':key})
        count=sum(v.get('requests',0) for v in usage.values())
        return {'record':record,'verification':{'state':'completed'},'current_usage':{'available':all(v.get('available',False) for v in usage.values()),'requests':count}}

def background_view(doc_type,mode,root,refresh):
    """Return a content-verified upload snapshot while fresh inputs are checked."""
    root=Path(root or ROOT);key=(str(root.resolve()),doc_type,mode)
    current=root/'quality/uploads'/('current-'+fingerprint([doc_type,mode])+'.json')
    record=None
    with STATE_LOCK:
        try:
            saved=read(current);record=load_record(saved['record_id'],doc_type,mode,root)
        except (OSError,ValueError,KeyError,TypeError):pass
        state=STATES.get(key)
        if (refresh or (record is None and state is None)) and (state is None or state['state']!='checking'):
            state={'state':'checking','started_at':now(),'error':None};STATES[key]=state
            threading.Thread(target=_refresh,args=(key,doc_type,mode,root),daemon=True,name='upload-quality-recheck').start()
        verification=copy.deepcopy(state or {'state':'idle','error':None})
    usage={'generative':metrics.ledger_summary(root/'runs/free_token_ledger.sqlite','generative'),'retrieval':metrics.ledger_summary(root/'retrieval/usage.sqlite','retrieval')}
    return {'record':record,'verification':verification,'current_usage':{'available':all(v.get('available',False) for v in usage.values()),'requests':sum(v.get('requests',0) for v in usage.values())}}

def _refresh(key,doc_type,mode,root):
    try:
        view(doc_type,mode,root)
        with STATE_LOCK:STATES[key].update(state='ready',finished_at=now(),error=None)
    except Exception as ex:
        with STATE_LOCK:STATES[key].update(state='failed',finished_at=now(),error=str(ex))

def load_record(record_id,doc_type='',mode='',root=None):
    import re
    if not re.fullmatch('[a-f0-9]{64}',record_id):raise ValueError('无效快照ID')
    folder=(Path(root or ROOT)/'quality/uploads/snapshots').resolve();path=folder/(record_id+'.json')
    if path.is_symlink() or path.resolve().parent!=folder:raise ValueError('非法快照路径')
    record=read(path)
    if record.get('scope')!='uploads' or record.get('record_id')!=record_id or record['data']['filters']!={'doc_type':doc_type,'mode':mode} or fingerprint(record['data'])!=record_id:raise ValueError('快照范围或内容校验未通过')
    return record

def exported(record_id,doc_type='',mode='',root=None):return load_record(record_id,doc_type,mode,root)['data']

def export_xlsx(data):
    from openpyxl import Workbook
    wb=Workbook();ws=wb.active;ws.title='上传质量记录'
    ws.append(['快照版本',data['version'],'更新时间',data['generated_at']]);ws.append(['独立抽取质量','未评测'])
    ws.append(['公告ID','公告名称','原运行状态','当前检查状态','文件状态','运行ID'])
    for d in data['documents']:ws.append([d['announcement_id'],d['title'],d.get('original_run_status'),d['status'],d.get('availability'),d.get('run_id')])
    history=wb.create_sheet('运行记录');history.append(['公告ID','运行ID','方式','状态','时间'])
    for r in data['history']:history.append([r['announcement_id'],r['run_id'],r['mode'],r['status'],r['started_at']])
    issues=wb.create_sheet('待处理问题');issues.append(['公告ID','运行ID','类别','位置','原因','下一步','页码'])
    checks=wb.create_sheet('字段检查');checks.append(['公告ID','运行ID','事件','字段','引用有效','页码','原因'])
    for d in data['documents']:
        rows=d.get('failure_triage',{}).get('issues') or [*d.get('structure_errors',[]),*d.get('business',{}).get('errors',[]),*[e for es in d.get('model_semantic_errors',{}).values() for e in es]]
        for reason in (d.get('run_error'),d.get('check_error')):
            if reason:issues.append([d['announcement_id'],d.get('run_id'),'运行检查','整份公告',str(reason),'打开运行详情核对',None])
        for r in rows:issues.append([d['announcement_id'],d.get('run_id'),r.get('label',r.get('category','检查问题')),r.get('path',r.get('field')),str(r.get('reason',r.get('message',r.get('reasons','')))),r.get('next_action','核对字段与原文'),json.dumps(r.get('pages',[]),ensure_ascii=False)])
        for r in d.get('field_checks',[]):checks.append([d['announcement_id'],d.get('run_id'),r.get('event_id'),r.get('field'),r.get('valid'),json.dumps(r.get('pages',[])),json.dumps(r.get('reasons',[]),ensure_ascii=False)])
    usage=wb.create_sheet('历史API账本');usage.append(['类别','模型','状态','请求数','已知Token','未知用量请求'])
    for v in data['usage'].values():
        for r in v['models']:usage.append([r['pool'],r['model'],r['state'],r['requests'],r['known_actual_tokens'],r['unknown_usage_requests']])
    for sheet in wb:
        sheet.freeze_panes='A3';sheet.auto_filter.ref=sheet.dimensions
        for col in sheet.columns:sheet.column_dimensions[col[0].column_letter].width=24
        for row in sheet:
            for cell in row:
                if cell.data_type=='f':cell.data_type='s'
    stream=io.BytesIO();wb.save(stream);return stream.getvalue()
