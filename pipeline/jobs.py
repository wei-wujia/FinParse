"""Disk-backed sequential batches; restart requires an explicit resume."""
import threading,uuid
from .common import ROOT,write,read,now,load_document
from .service import run,live_preflight
from .type_specs import fields
LOCK=threading.RLock();WORKER=None
def job_path(jid):
    if not isinstance(jid,str) or not __import__('re').fullmatch(r'[a-f0-9]{32}',jid):raise ValueError('无效任务ID')
    return ROOT/'jobs'/jid/'job.json'
def list_jobs():return sorted([read(p) for p in (ROOT/'jobs').glob('*/job.json')],key=lambda j:j['created_at'],reverse=True)
def adopt_finished(item,mode):
    """Recover the commit gap after run completion but before job update."""
    rid=item.get('run_id')
    if not rid:return False
    folder=(ROOT/'runs'/rid).resolve()
    if folder.parent!=(ROOT/'runs').resolve():raise ValueError('任务运行路径越界')
    path=folder/'run.json'
    if not path.exists():return False
    r=read(path)
    if r.get('announcement_id')!=item['announcement_id'] or r.get('mode')!=mode:raise ValueError('任务与运行来源不匹配')
    if r.get('status') not in ('completed','quality_failed','partial_failure','failed'):return False
    if r['status'] in ('completed','quality_failed') and not all((folder/n).exists() for n in ('result.json','export.json','result.xlsx')):return False
    item.update({k:r.get(k) for k in ('status','run_id','error','event_count','new_api_calls','model_response_source')})
    item['recovery_source']='已完成运行记录；未重新处理或请求'
    return True

def unknown_send(item):
    rid=item.get('run_id')
    if not rid:return False
    folder=(ROOT/'runs'/rid).resolve()
    if folder.parent!=(ROOT/'runs').resolve():return True
    path=folder/'run.json'
    return path.exists() and read(path).get('mode')=='ocr_llm_live' and read(path).get('status')=='running'

def recover():
    from .release_io import exclusive
    try:
        with exclusive(ROOT/'jobs/worker-lease'):return _recover()
    except PermissionError:return {'active_worker':True,'recovery_skipped':True}

def _recover():
    for j in list_jobs():
        if j['status']=='running':
            j['status']='interrupted'
            for item in j['items']:
                if item['status']=='running' and not adopt_finished(item,j['mode']):item.update(status='interrupted',error='服务中断；已绑定运行保留，真实收件不确定时禁止自动重发')
            write(job_path(j['job_id']),j)
def create(ids,mode='ocr_rules'):
    if mode not in ('rules','ocr_rules','ocr_llm','ocr_llm_live'):raise ValueError('未知模式')
    if not isinstance(ids,list) or not 0<len(ids)<=100 or any(not isinstance(i,str) for i in ids):raise ValueError('每批1至100份公告')
    ids=list(dict.fromkeys(ids));rows=[]
    for aid in ids:
        meta,_=load_document(aid)
        if mode=='ocr_llm_live':
            live_preflight(aid)
        rows.append({'announcement_id':aid,'doc_type':meta.get('doc_type','pledge'),'status':'queued','run_id':None})
    jid=uuid.uuid4().hex;j={'job_id':jid,'created_at':now(),'mode':mode,'status':'queued','items':rows,'message':'已排队','revision':1}
    write(job_path(jid),j);return j
def summarize(j):
    j['finished_count']=sum(x['status'] in ('completed','failed','quality_failed','partial_failure','blocked') for x in j['items'])
    j['success_count']=sum(x['status']=='completed' for x in j['items']);j['failed_count']=sum(x['status'] in ('failed','quality_failed','partial_failure','blocked') for x in j['items']);return j
def start(jid,resume=False):
    global WORKER
    with LOCK:
        if WORKER and WORKER.is_alive():raise RuntimeError('已有批量任务运行，请等待完成')
        j=read(job_path(jid))
        if j['status']=='running':raise RuntimeError('任务正在运行')
        if j['status']=='completed':return j
        if resume:
            for item in j['items']:
                if item['status'] not in ('completed','quality_failed'):
                    meta,_=load_document(item['announcement_id'])
                    if meta.get('doc_type','pledge')!=item['doc_type']:
                        raise RuntimeError('公告类型已更正，请新建任务；历史任务保留原类型')
            for item in j['items']:
                if item.get('run_id'):adopt_finished(item,j['mode'])
                if item['status'] in ('completed','quality_failed'):continue
                if j['mode']=='ocr_llm_live' and unknown_send(item):
                    item.update(status='blocked',uncertain_send=True,error='上次真实运行未结束；先核对已收响应，不自动新建请求')
                    continue
                if item['status']!='completed':
                    item.setdefault('previous_attempts',[]).append({k:v for k,v in item.items() if k!='previous_attempts'})
                    for k in ('error','event_count','run_id'):item.pop(k,None)
                    item['status']='queued'
        j.update(status='running',message='开始处理',revision=j['revision']+1);write(job_path(jid),summarize(j))
        WORKER=threading.Thread(target=work,args=(jid,),daemon=True);WORKER.start();return j
def work(jid):
    from .release_io import exclusive
    try:
        with exclusive(ROOT/'jobs/worker-lease'):return _work(jid)
    except Exception as exc:
        j=read(job_path(jid));j.update(status='interrupted',message=f'批处理工作进程异常：{type(exc).__name__}: {exc}')
        write(job_path(jid),summarize(j))

def _work(jid):
    j=read(job_path(jid));stop=False
    for item in j['items']:
        if item['status'] in ('completed','quality_failed','partial_failure','failed'):continue
        if item.get('uncertain_send'):
            stop=True;continue
        if stop:item.update(status='blocked',error='本批真实调用已停止，未发送请求');continue
        item['status']='running';j['current_document']=item['announcement_id'];write(job_path(jid),summarize(j))
        def progress(s):
            with LOCK:j['message']=s;write(job_path(jid),summarize(j))
        def started(r):
            from .access_control import register_run
            register_run(r['run_id'],item['announcement_id'],jid,root=ROOT)
            item['run_id']=r['run_id'];item['run_started_at']=r['started_at']
            write(job_path(jid),summarize(j))
        try:
            options={}
            if j.get('retry_pages'):options={'retry_pages':j['retry_pages'][item['announcement_id']],'retry_of':j['retry_of']}
            result=run(item['announcement_id'],j['mode'],progress=progress,on_started=started,**options)
            item.update(status=result['status'],run_id=result['run_id'],error=result.get('error'),event_count=result.get('event_count'),new_api_calls=result.get('new_api_calls',0),model_response_source=result.get('model_response_source'),transport_blocked=result.get('transport_blocked',False))
            if j['mode']=='ocr_llm_live' and (result['status'] in ('failed','blocked','interrupted') or result.get('transport_blocked')):stop=True
        except Exception as e:
            item.update(status='failed',error=f'{type(e).__name__}: {e}')
            if j['mode']=='ocr_llm_live':stop=True
        write(job_path(jid),summarize(j))
    j.update(status='completed' if all(x['status']=='completed' for x in j['items']) else 'partial_failure',finished_at=now(),message='批量处理结束；结果仍需业务复核')
    try:
        docs=[read(ROOT/'runs'/i['run_id']/'result.json') for i in j['items'] if i.get('run_id') and (ROOT/'runs'/i['run_id']/'result.json').exists()]
        folder=job_path(jid).parent;names=list(dict.fromkeys(f for i in j['items'] for f in fields(i['doc_type'])))
        write(folder/'batch.json',{'job':summarize(j),'documents':docs,'notice':'仅已生成结果，不完整或失败项保留于job；不作为独立准确率'})
        if docs:
            write(folder/'export.json',{'fields':names,'documents':docs});from .release_export import excel;excel(folder);j['exports']=['batch.json','result.xlsx','export.json']
    except Exception as e:j['export_error']=f'{type(e).__name__}: {e}'
    write(job_path(jid),summarize(j))
