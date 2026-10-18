"""Single HTTP authorization boundary and audience-specific read projections."""
import hmac,json
from urllib.parse import urlparse,parse_qs,unquote
from pipeline.common import ROOT,read,VERSION
from pipeline import access_control as ac,operation_audit as audit,jobs
from pipeline import http_policy

UNHANDLED=object()

def enter(handler,write=False):
    handler.extra_headers={}
    port=handler.server.server_port
    if not http_policy.allowed_host(handler.headers.get('Host',''),port):
        raise ac.AccessError('访问域名未获允许')
    ac.initialize()
    user=ac.authenticate(handler.headers.get('Cookie'),touch=write or handler.headers.get('X-FinParse-Activity')=='1')
    handler.user=user
    path=urlparse(handler.path).path
    if path in ('/api/auth/me','/api/auth/login','/api/auth/setup','/api/auth/register'):return user
    if path.startswith(('/api/','/files/')):
        if not user:raise ac.AccessError('请先登录',401)
        if user['must_change'] and path not in ('/api/auth/password','/api/auth/logout'):raise ac.AccessError('请先修改初始密码',428)
        if write and not hmac.compare_digest(handler.headers.get('X-CSRF-Token',''),user['csrf']):raise ac.AccessError('操作凭据已失效，请刷新页面')
        if path.startswith('/files/'):ac.authorize_file(user,unquote(path[7:]))
        if path in ('/api/project/current','/api/project/export','/api/release/summary','/api/closure/summary'):ac.require_admin(user)
        q=parse_qs(urlparse(handler.path).query)
        if path in ('/api/document','/api/page','/api/parse-image'):
            aid=q.get('id',[''])[0];ac.authorize_doc(user,aid)
            rid=q.get('run',[None])[0]
            if rid:
                # Resolve and validate path before opening any run metadata.
                folder=(ROOT/'runs'/rid).resolve()
                if folder.parent!=(ROOT/'runs').resolve():raise ac.AccessError('无效运行',404)
                row=read(folder/'run.json');ac.authorize_run(user,row)
                if row.get('announcement_id')!=aid:raise ac.AccessError('公告与运行不符',404)
            elif not ac.admin(user):raise ac.AccessError('请选择上传公告的运行记录',404)
    return user

def get(handler,path,q):
    user=handler.user
    if path=='/api/auth/me':
        value={'initialized':ac.configured(),'user':ac.public_user(user) if user else None,'csrf':user['csrf'] if user else None}
        if q.get('origin_check')==['1']:
            names=('Host','Origin','X-FinParse-Origin','Sec-Fetch-Site')
            value['origin_check']={'configured_origin':http_policy.public_origin(),'received':{k:(handler.headers.get(k) or '')[:256] for k in names}}
        return handler.json(value)
    if path=='/api/auth/users':return handler.json({'users':ac.users(user)})
    if path=='/api/auth/registrations':return handler.json({'registrations':ac.registrations(user)})
    if path.startswith('/api/result-repairs/'):
        from pipeline import result_repairs as repairs
        if path.endswith('/context'):return handler.json(repairs.context(user,{k:q.get(k,[''])[0] for k in ('id','run')}))
        if path.endswith('/status'):return handler.json(repairs.public_operation(repairs.operation(user,q.get('operation_id',[''])[0])))
        raise ac.AccessError('接口不存在',404)
    if path=='/api/catalog':
        from pipeline.catalog import catalog
        ids=ac.upload_ids();out=[]
        for d in catalog():
            if not ac.admin(user) and d['announcement_id'] not in ids:continue
            editable=True
            try:ac.authorize_doc(user,d['announcement_id'],write=True)
            except ac.AccessError:editable=False
            out.append({**d,'can_modify':editable,'data_scope':'uploads' if d['announcement_id'] in ids else 'training'})
        return handler.json({'available':out,'history':[{'announcement_id':d['announcement_id'],'title':d['title'],'sec_name':d['company'],'doc_type':d['doc_type']} for d in read(ROOT/'history/index.json')['documents']] if ac.admin(user) else []})
    if path=='/api/runs':
        from app.presentation import present_run
        rows=[read(p) for p in (ROOT/'runs').glob('*/run.json')]
        ownership=ac.ownership_snapshot() if not ac.admin(user) else None
        rows=[r for r in rows if ac.admin(user) or ac.run_scope(r,ownership=ownership)=='uploads']
        return handler.json(sorted([present_run(r) for r in rows],key=lambda r:(r.get('started_at',''),r['run_id']),reverse=True))
    if path=='/api/status':
        from app.presentation import present_job
        from pipeline.service import live_status
        visible=[];ownership=ac.ownership_snapshot()
        for job in jobs.list_jobs():
            ctx=ac.job_context(job,ownership=ownership)
            if not ac.admin(user) and ctx['scope']!='uploads':continue
            visible.append({**present_job(job),'can_resume':ac.admin(user) or ctx['owner_id']==user['id']})
        from pipeline.release_status import issues
        return handler.json({'live':live_status(),'jobs':visible,'version':VERSION,'viewer':{'id':user['id'],'role':user['role']},'issues':issues() if ac.admin(user) else {'items':[]},'ocr':{'engine':'onnx_mobile','device':'cpu'}})
    if path in ('/api/audit','/api/audit/export'):
        query={k:q.get(k,[''])[0] for k in ('q','action','outcome','page')}
        data=audit.listing(query,export=True)
        if not ac.admin(user):
            ids=ac.upload_ids()
            def allowed(row):
                if row.get('action') in ('login','logout','password'):return row.get('actor_id')==user['id']
                if row.get('action') in ('account_create','account_update','setup','register','registration_review'):return False
                subject=row.get('subject',{});result=row.get('result',{})
                refs=[subject.get('id'),result.get('announcement_id'),*subject.get('ids',[])]
                if any(a for a in refs):return all(a in ids for a in refs if a)
                jid=subject.get('job_id') or result.get('job_id')
                if jid:
                    try:return ac.job_context(read(jobs.job_path(jid)))['scope']=='uploads'
                    except (OSError,ValueError):return False
                return row.get('data_scope')=='uploads' and row.get('action')=='upload'
            data['rows']=[r for r in data['rows'] if allowed(r)]
        data['total']=len(data['rows']);data['pages']=max(1,(data['total']+9)//10);data['page']=min(max(1,int(query['page'] or 1)),data['pages'])
        if not path.endswith('/export'):data['rows']=data['rows'][(data['page']-1)*10:data['page']*10]
        data.pop('scope',None);data.pop('receipts',None)
        return handler.json(data)
    if path.startswith('/api/quality/'):
        scope=ac.scope(user,q.get('scope',['uploads'])[0]);kind=q.get('doc_type',[''])[0];mode=q.get('mode',[''])[0]
        from pipeline import upload_quality as uploads,quality_snapshot as training,quality_metrics as metrics
        if path.endswith('/snapshot'):
            module=uploads if scope=='uploads' else training
            options={'background':q.get('background',['0'])[0]=='1'} if scope=='uploads' else {}
            return handler.json(module.view(kind,mode,ROOT,refresh=q.get('refresh',['1'])[0]!='0',**options))
        if path not in ('/api/quality/export','/api/quality/summary'):raise ac.AccessError('接口不存在',404)
        module=uploads if scope=='uploads' else training
        if 'snapshot_record' in q:data=module.exported(q['snapshot_record'][0],kind,mode,ROOT)
        else:data=(uploads if scope=='uploads' else metrics).summary(kind,mode,ROOT)
        if path.endswith('/summary'):return handler.json(data)
        fmt=q.get('format',['json'])[0]
        if fmt not in ('json','xlsx'):raise ValueError('仅支持JSON或Excel导出')
        payload=(uploads if scope=='uploads' else metrics).export_xlsx(data) if fmt=='xlsx' else json.dumps(data,ensure_ascii=False,indent=2).encode()
        return handler.send(payload,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if fmt=='xlsx' else 'application/json; charset=utf-8')
    if path.startswith('/api/retrieval/'):
        from pipeline import retrieval
        scope=ac.scope(user,q.get('scope',['uploads'])[0])
        with retrieval.workspace(scope):
            if path.endswith('/status'):return handler.json(retrieval.status())
            if path.endswith('/export'):return handler.json(retrieval.exported(q['id'][0]))
            if path.endswith('/source'):
                d,p=retrieval.source(q['id'][0]);return handler.json({'document':d,'parsed':p})
        raise ac.AccessError('接口不存在',404)
    return UNHANDLED

def post(handler,p):
    path=handler.path;user=handler.user
    if path.startswith('/api/result-repairs/'):
        from pipeline.service import repair_result
        action=path.rsplit('/',1)[-1]
        if action not in ('auto','check','commit'):raise ac.AccessError('接口不存在',404)
        return repair_result(action,user,p),202 if action=='auto' else 200
    if path=='/api/auth/register':
        if handler.headers.get('X-FinParse')!='1':raise ac.AccessError('请通过本机注册页操作')
        with audit.operation('register',{'username':p.get('username')},handler.client_address[0]) as result:
            value=ac.register(p.get('username'),p.get('password'),handler.client_address[0]);result.update(id=value['id'],status=value['status'])
        return value,202
    if path=='/api/auth/registrations/review':
        ac.require_admin(user)
        with audit.operation('registration_review',{'id':p.get('id')},handler.client_address[0]) as result:
            value=ac.review_registration(user,p.get('id'),p.get('decision'));result.update(value)
        return value,200
    if path in ('/api/auth/login','/api/auth/setup'):
        if handler.headers.get('X-FinParse')!='1':raise ac.AccessError('请通过本机登录页操作')
        if path.endswith('/setup'):
            initial=ac.setup(p.get('username'),p.get('password'))
            with ac.actor_context(initial),audit.operation('setup',{'username':initial['username']},handler.client_address[0]):pass
        try:token,csrf,user=ac.login(p.get('username'),p.get('password'),handler.client_address[0])
        except Exception:
            with audit.operation('login',{'username':p.get('username')},handler.client_address[0]):raise
        handler.extra_headers['Set-Cookie']=f'{ac.COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=28800'+http_policy.cookie_security()
        with ac.actor_context(user),audit.operation('login',{},handler.client_address[0]):pass
        return {'user':user,'csrf':csrf},200
    if path=='/api/auth/logout':
        with audit.operation('logout',{}):ac.logout(user)
        handler.extra_headers['Set-Cookie']=f'{ac.COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0'+http_policy.cookie_security()
        return {'logged_out':True},200
    if path=='/api/auth/password':
        with audit.operation('password',{}):ac.change_password(user,p.get('old_password'),p.get('password'))
        return {'updated':True},200
    if path in ('/api/auth/users/create','/api/auth/users/update'):
        ac.require_admin(user)
        with audit.operation('account_create' if path.endswith('/create') else 'account_update',{'id':p.get('id'),'username':p.get('username')}):
            value=ac.create_user(user,p.get('username'),p.get('password')) if path.endswith('/create') else ac.update_user(user,p.get('id'),p.get('disabled'),p.get('password'))
        return value,200
    if path.startswith('/api/retrieval/'):
        from pipeline import retrieval
        scope=ac.scope(user,p.get('scope','uploads'))
        with retrieval.workspace(scope):
            if path.endswith('/build'):return retrieval.start_build(p.get('ids')),202
            if path.endswith('/search'):return retrieval.search(p['query'],p.get('filters'),p.get('mode','hybrid'),p.get('limit',10)),200
    if path=='/api/upload':
        from pipeline.catalog import import_pdf,LOCK
        with LOCK:
            value=import_pdf(p['filename'],p['base64'],p.get('doc_type','auto'),upload_context=True,actor=user)
            ac.register_upload(value['announcement_id'],user)
        editable=True
        try:ac.authorize_doc(user,value['announcement_id'],write=True)
        except ac.AccessError:editable=False
        return {**value,'can_modify':editable},201
    if path in ('/api/document-type','/api/document-delete'):
        ac.authorize_doc(user,p['id'],write=True)
    if path=='/api/jobs':
        from pipeline.catalog import LOCK
        ids=p.get('ids')
        if not isinstance(ids,list) or not ids:raise ValueError('请选择公告')
        for aid in ids:ac.authorize_doc(user,aid)
        scopes={'uploads' if ac.is_upload(aid) else 'training' for aid in ids}
        if len(scopes)!=1:raise ValueError('上传公告与训练公告请分别建立任务')
        if p.get('mode','ocr_rules') not in ('rules','ocr_rules','ocr_llm_live'):raise ValueError('正式任务仅支持三种抽取方式')
        with LOCK:
            j=jobs.create(ids,p.get('mode','ocr_rules'));ac.remember_job(j['job_id'],user,scopes.pop());return jobs.start(j['job_id']),202
    if path=='/api/resume':ac.authorize_job(user,read(jobs.job_path(p['job_id'])),write=True)
    if path=='/api/retry-pages':
        ac.authorize_doc(user,p['id']);folder=(ROOT/'runs'/p['run']).resolve()
        if folder.parent!=(ROOT/'runs').resolve():raise ValueError('无效运行ID')
        ac.authorize_run(user,read(folder/'run.json'))
    return UNHANDLED
