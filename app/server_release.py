"""Loopback-only formal processing and historical source review."""
import argparse,json,mimetypes,socket,sys,threading
from pathlib import Path
from urllib.parse import urlparse,parse_qs,unquote
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,read,write,now,VERSION
from pipeline.catalog import catalog,import_pdf,set_document_type,delete_document,LOCK as CATALOG_LOCK
from pipeline import operation_audit as audit
from pipeline import jobs
from pipeline.service import live_status
from pipeline.type_specs import fields,LABELS
from pipeline import retrieval
from pipeline import quality_metrics
from pipeline import access_control as access
from pipeline import http_policy
from app import access_routes
from app.presentation import present_run,present_job,present_release
LOCK=threading.Lock()

def history():return read(ROOT/'history/index.json')['documents']
def document(aid,run=None):
    if run:
        folder=(ROOT/'runs'/run).resolve()
        if folder.parent!=(ROOT/'runs').resolve():raise ValueError('非法运行ID')
        parsed=read(folder/'parsed.json')
        d=read(folder/'result.json') if (folder/'result.json').exists() else {'document':parsed['document'],'fields':fields(parsed['document'].get('doc_type','pledge')),'field_labels':LABELS,'stages':{},'events':[],'workflow_status':'必需解析区域失败；未生成抽取结果','processing':{'reliability':parsed.get('reliability')}}
        if d['document']['announcement_id']!=aid:raise ValueError('公告ID与运行不符')
        return d,parsed
    h=next(d for d in history() if d['announcement_id']==aid)
    parsed=read(ROOT/h['source_parse']);m=parsed['document']
    return {'document':{**m,'doc_type':h['doc_type']},'stages':h['stages'],'fields':fields(h['doc_type']),'field_labels':LABELS,'historical_result':True,'workflow_status':'历史AI核验开发候选；非独立准确率'},parsed

class Handler(__import__('http.server',fromlist=['BaseHTTPRequestHandler']).BaseHTTPRequestHandler):
    def json(self,v,status=200):
        data=json.dumps(v,ensure_ascii=False).encode('utf-8');self.send(data,'application/json; charset=utf-8',status)
    def send(self,data,content,status=200):
        try:
            self.send_response(status);self.send_header('Content-Type',content);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            for key,value in getattr(self,'extra_headers',{}).items():self.send_header(key,value)
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
    def log_message(self,*args):pass
    def do_GET(self):
        try:
            access_routes.enter(self)
            u=urlparse(self.path)
            value=access_routes.get(self,u.path,parse_qs(u.query))
            if value is not access_routes.UNHANDLED:return value
            return self.read_resource()
        except access.AccessError as ex:return self.json({'error':str(ex)},ex.status)
        except PermissionError as ex:return self.json({'error':str(ex)},403)
        except (FileNotFoundError,StopIteration):return self.json({'error':'记录不存在'},404)
        except Exception as ex:return self.json({'error':str(ex)},400)
    def read_resource(self):
        u=urlparse(self.path);q=parse_qs(u.query);path=u.path
        try:
            if path in ('/api/project/current','/api/project/export'):
                from pipeline.state_projection import current
                return self.json(current(ROOT))
            if path=='/api/release/summary':
                from pipeline.release_status import summary
                return self.json(present_release(summary()))
            if path=='/api/closure/summary':
                data=read(ROOT/'reports/issue-closure-v1610.json')
                filters={k:q.get(k,[''])[0] for k in ('status','announcement_id','group')}
                rows=[dict(x,group=group) for group in ('omissions','pledge14','historical37') for x in data[group]]
                selected=[x for x in rows if all(not v or str(x.get(k,''))==v for k,v in filters.items())]
                return self.json({'version':data['version'],'time':data['time'],'counts':data['counts'],'total':len(rows),'selected':len(selected),'rows':selected,'notice':data['notice']})
            if path=='/api/document':
                d,p=document(q['id'][0],q.get('run',[None])[0])
                from pipeline.stage_quality import audit_stages
                return self.json({'result':d,'parsed':p,'stage_checks':audit_stages(d,p,ROOT)})
            if path=='/api/parse-image':
                _,p=document(q['id'][0],q['run'][0]);pn=int(q['page'][0])
                if not 1<=pn<=len(p['pages']):raise ValueError('页码超出范围')
                page=p['pages'][pn-1];rid=int(q.get('region',['0'])[0])
                region=next((r for r in page.get('regions',[]) if r['region_id']==rid),None)
                if rid and region is None:raise ValueError('区域不属于该运行')
                image=(region or {}).get('image') or page.get('image');target=(ROOT/image).resolve()
                if not target.is_relative_to((ROOT/'data/ocr_images').resolve()) and not target.is_relative_to((ROOT/'data/pages').resolve()):raise ValueError('图像路径不属于公开原图目录')
                if target.suffix!='.png':raise ValueError('非页面图像')
                return self.send(target.read_bytes(),'image/png')
            if path=='/api/page':
                aid=q['id'][0];pn=int(q['page'][0]);_,p=document(aid,q.get('run',[None])[0])
                if not 1<=pn<=len(p['pages']):raise ValueError('页码超出原文范围')
                from pipeline.release_guard import eligible
                meta,pdf=eligible(aid,include_deleted=True);target=ROOT/'data/pages'/aid/f'p-{pn}.png'
                with LOCK:
                    if not target.exists():
                        import pypdfium2 as pdfium
                        target.parent.mkdir(parents=True,exist_ok=True)
                        with pdfium.PdfDocument(str(pdf)) as source:
                            page=source[pn-1];image=page.render(scale=2).to_pil();image.save(target);image.close();page.close()
                return self.send(target.read_bytes(),'image/png')
            if path in ('/','/acceptance'):file=ROOT/'app/index.html'
            elif path.startswith('/assets/'):
                # Only two public presentation files; never serve arbitrary app paths.
                assets={'/assets/styles.css':('styles.css','text/css; charset=utf-8'),
                        '/assets/app.js':('app.js','text/javascript; charset=utf-8'),
                        '/assets/retrieval.js':('retrieval.js','text/javascript; charset=utf-8'),
                        '/assets/retrieval.css':('retrieval.css','text/css; charset=utf-8'),
                        '/assets/quality.js':('quality.js','text/javascript; charset=utf-8'),
                        '/assets/quality.css':('quality.css','text/css; charset=utf-8')}
                assets['/assets/closure.js']=('closure.js','text/javascript; charset=utf-8')
                assets['/assets/result-repairs.js']=('result-repairs.js','text/javascript; charset=utf-8')
                assets['/assets/result-repairs.css']=('result-repairs.css','text/css; charset=utf-8')
                assets['/assets/reliability.js']=('reliability.js','text/javascript; charset=utf-8')
                assets['/assets/ui-model.js']=('ui-model.js','text/javascript; charset=utf-8')
                assets['/assets/ui-workbench.js']=('ui-workbench.js','text/javascript; charset=utf-8')
                assets['/assets/ui-v1615.css']=('ui-v1615.css','text/css; charset=utf-8')
                assets['/assets/ui-v1617.css']=('ui-v1617.css','text/css; charset=utf-8')
                assets['/assets/ui-v1618.css']=('ui-v1618.css','text/css; charset=utf-8')
                assets['/assets/workbench-core.js']=('workbench-core.js','text/javascript; charset=utf-8')
                assets['/assets/process-tasks.js']=('process-tasks.js','text/javascript; charset=utf-8')
                assets['/assets/audit.js']=('audit.js','text/javascript; charset=utf-8')
                assets['/assets/result-review.js']=('result-review.js','text/javascript; charset=utf-8')
                assets['/assets/auth.js']=('auth.js','text/javascript; charset=utf-8')
                assets['/assets/auth.css']=('auth.css','text/css; charset=utf-8')
                assets['/assets/triage.js']=('triage.js','text/javascript; charset=utf-8')
                for name in ('ui-base.css','ui-workbench.css','ui-brand.css'):
                    assets['/assets/'+name]=(name,'text/css; charset=utf-8')
                if path not in assets:return self.json({'error':'禁止访问此资源'},403)
                name,content=assets[path]
                return self.send((ROOT/'app/assets'/name).read_bytes(),content)
            elif path.startswith('/files/'):
                relative=unquote(path[7:]);file=(ROOT/relative).resolve()
                if not file.is_relative_to(ROOT) or not relative.startswith(('runs/','jobs/','history/','data/pages/','data/pdfs/','reports/')) or file.suffix not in ('.json','.xlsx','.png','.pdf','.md'):
                    return self.json({'error':'禁止访问此文件'},403)
                if 'free_token_ledger' in relative:return self.json({'error':'账本不通过网页导出'},403)
            else:return self.json({'error':'不存在'},404)
            if not file.is_file():return self.json({'error':'文件尚未生成'},404)
            return self.send(file.read_bytes(),mimetypes.guess_type(file)[0] or 'application/octet-stream')
        except Exception as ex:return self.json({'error':str(ex)},400)
    def do_POST(self):
        action=audit.ACTIONS.get(self.path)
        try:
            access_routes.enter(self,write=True)
            if not http_policy.allowed_origin(self.headers.get('Origin'),self.headers.get('Host',''),self.server.server_port,self.headers.get('X-FinParse-Origin'),self.headers.get('Sec-Fetch-Site')):
                with audit.operation(action,{},self.client_address[0]):raise PermissionError(http_policy.origin_rejection_message(self.headers.get('X-FinParse-Origin')))
            size=int(self.headers.get('Content-Length','0'));limit=36*1024*1024 if self.path=='/api/upload' else 100000
            try:
                if not 0<size<=limit:raise ValueError('请求大小不符')
                p=json.loads(self.rfile.read(size))
                if not isinstance(p,dict):raise ValueError('请求需为对象')
            except Exception:
                with audit.operation(action,{},self.client_address[0]):raise ValueError('请求格式或大小不符')
            with access.actor_context(self.user),audit.operation(action,p,self.client_address[0]) as receipt:
                value,status=self.post_action(p)
                if isinstance(value,dict):
                    receipt.update({k:value[k] for k in ('announcement_id','job_id','title','sha256','deduplicated','restored','removed','source_preserved','history_preserved') if k in value})
            return self.json(value,status)
        except access.AccessError as ex:return self.json({'error':str(ex)},ex.status)
        except PermissionError as ex:return self.json({'error':str(ex)},403)
        except RuntimeError as ex:return self.json({'error':str(ex)},409)
        except Exception as ex:return self.json({'error':str(ex)},400)

    def post_action(self,p):
        value=access_routes.post(self,p)
        if value is not access_routes.UNHANDLED:return value
        if self.path=='/api/document-type':return set_document_type(p['id'],p['doc_type'],p['revision']),200
        if self.path=='/api/document-delete':return delete_document(p['id']),200
        if self.path=='/api/resume':
            with CATALOG_LOCK:return jobs.start(p['job_id'],resume=True),202
        if self.path=='/api/retry-pages':
            with CATALOG_LOCK:
                d,doc=document(p['id'],p['run'])
                from pipeline.reliability import inspect
                allowed=inspect(doc)['failed_pages'];pages=p.get('pages',allowed)
                if not isinstance(pages,list) or not pages or any(type(n)!=int or n not in allowed for n in pages):raise ValueError('仅可重试该运行的失败页；成功页不能重复识别')
                j=jobs.create([p['id']],'ocr_rules');j.update(retry_pages={p['id']:sorted(set(pages))},retry_of=p['run'])
                access.remember_job(j['job_id'],self.user,'uploads' if access.is_upload(p['id']) else 'training')
                write(jobs.job_path(j['job_id']),j)
                return jobs.start(j['job_id']),202
        return {'error':'未知接口'},404

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--port',type=int,default=__import__('pipeline.report_catalog',fromlist=['profile']).profile()['port']);args=ap.parse_args();jobs.recover();retrieval.recover()
    access.initialize()
    http_policy.require_hosted_accounts()
    with retrieval.workspace('uploads'):retrieval.recover()
    retrieval.start_index_monitor()
    from http.server import ThreadingHTTPServer
    server=ThreadingHTTPServer((http_policy.bind_address(),args.port),Handler);print((http_policy.public_origin() or f'http://127.0.0.1:{args.port}')+'/',flush=True);server.serve_forever()

