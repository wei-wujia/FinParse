"""Small isolated HTTP workspace with real sessions, never a production bypass."""
import contextlib,json,shutil,tempfile,threading,secrets
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import httpx
from pipeline import common,access_control as ac,quality_metrics
from pipeline.common import ROOT,read,write
from app import server_release as server
from pipeline.retrieval_transport import Client
ISOLATED_REQUEST=Client.request

class Sandbox:
    def __enter__(self):
        parent=ROOT.parent/'delivery_checks';parent.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='v1641-access-',dir=parent);self.root=Path(self.temp.name)
        assert self.root.resolve().parent==parent.resolve()
        self.stack=contextlib.ExitStack();self.clients=[]
        shutil.copytree(ROOT/'app',self.root/'app');(self.root/'pipeline').mkdir();shutil.copy2(ROOT/'pipeline/upload_quality.py',self.root/'pipeline/upload_quality.py')
        for name in ('runtime-dependencies.json','retrieval.json','historical-test-jobs.json'):
            shutil.copy2(ROOT/'config'/name,self.root/'config'/name) if (self.root/'config').exists() else ((self.root/'config').mkdir(),shutil.copy2(ROOT/'config'/name,self.root/'config'/name))
        self.template=read(ROOT/'data/uploads_manifest.json')[0];self.ids=['upload-own-a','upload-own-b','upload-legacy','upload-unrun','upload-missing','upload-partial']
        metas=[]
        for aid in self.ids:
            meta={**self.template,'announcement_id':aid,'filename':aid+'.pdf','title':'测试企业关于股权质押的公告 · '+aid}
            target=self.root/'data/pdfs'/meta['filename'];target.parent.mkdir(exist_ok=True,parents=True);shutil.copy2(ROOT/'data/pdfs'/self.template['filename'],target);metas.append(meta)
        write(self.root/'data/uploads_manifest.json',metas)
        training=read(ROOT/'config/retrieval-corpus.json')['documents'][0];self.training=training['announcement_id'];self.training_meta=training
        shutil.copy2(ROOT/'data/pdfs'/training['filename'],self.root/'data/pdfs'/training['filename'])
        write(self.root/'data/manifest.json',[{**training,'split':'train'}]);write(self.root/'config/evaluation-splits.json',{'documents':[]})
        write(self.root/'history/index.json',{'documents':[]});write(self.root/'reports/training.json',{'private':'training-report'})
        for name in ('current-quality.json','issue-closure-v1610.json'):
            shutil.copy2(ROOT/'reports'/name,self.root/'reports'/name)
        write(self.root/'config/sealed_signatures.json',[])
        for aid,status in [(self.ids[0],'completed'),(self.ids[1],'completed'),(self.ids[2],'quality_failed'),(self.ids[4],'completed'),(self.ids[5],'partial_failure'),(self.training,'completed')]:self.seed_run(aid,status,parsed=aid not in (self.training,self.ids[4]))
        write(self.root/'jobs'/('1'*32)/'job.json',{'job_id':'1'*32,'created_at':'2026-10-16T00:00:00+00:00','mode':'rules','status':'partial_failure','revision':1,'items':[{'announcement_id':self.ids[0],'status':'failed','run_id':'run-'+self.ids[0]}]})
        code=__import__('pipeline.dependencies',fromlist=['hashes']).hashes(ROOT,domain='validation')
        for name in ('pipeline.common','pipeline.catalog','pipeline.jobs','pipeline.upload_sources','pipeline.upload_quality','pipeline.retrieval','pipeline.retrieval_transport','pipeline.release_guard','app.server_release','app.access_routes','app.presentation'):
            module=__import__(name,fromlist=['ROOT']);self.stack.enter_context(patch.object(module,'ROOT',self.root))
        self.stack.enter_context(patch('pipeline.retrieval.FOLDER',self.root/'retrieval'))
        self.stack.enter_context(patch('pipeline.dependencies.hashes',return_value=code))
        self.stack.enter_context(patch('pipeline.quality_metrics.summary',return_value=read(ROOT/'reports/current-quality.json')))
        self.stack.enter_context(patch('pipeline.release_status.issues',return_value={'items':[]}))
        self.stack.enter_context(patch('pipeline.service.live_status',return_value={'ready':True,'model':'isolated-fixture'}))
        self.stack.enter_context(patch.object(server,'live_status',return_value={'ready':True,'model':'isolated-fixture'}))
        self.stack.enter_context(patch('pipeline.free_model_pool.FreeModelClient.request',side_effect=AssertionError('No live extraction in acceptance')))
        self.stack.enter_context(patch('pipeline.retrieval_transport.Client.request',side_effect=AssertionError('No real vector requests in acceptance')))
        self.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler);self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start();self.url='http://127.0.0.1:'+str(self.http.server_port)
        self.password='Fixture_'+secrets.token_urlsafe(18);self.admin=self.client()
        r=self.admin.post('/api/auth/setup',json={'username':'admin_fixture','password':self.password});assert r.status_code==200,r.text
        self.set_csrf(self.admin,r)
        self.a=self.new_user('user_a');self.b=self.new_user('user_b')
        for aid,user in [(self.ids[0],self.a),(self.ids[1],self.b)]:
            with ac.connect() as db:db.execute('UPDATE documents SET owner_id=?,legacy=0 WHERE id=?',(user.get('/api/auth/me').json()['user']['id'],aid))
        ac.remember_job('1'*32,self.a.get('/api/auth/me').json()['user'],'uploads')
        return self
    def seed_run(self,aid,status,parsed=True,rid=None,time='2026-10-16T00:00:00+00:00'):
        rid=rid or 'run-'+aid;folder=self.root/'runs'/rid
        row={'run_id':rid,'announcement_id':aid,'doc_type':'pledge','mode':'ocr_rules','status':status,'started_at':time,'elapsed_seconds':1.2,'cache_hit':True,'event_count':1}
        write(folder/'run.json',row)
        if parsed:
            src=next((p.parent for p in (ROOT/'runs').glob('*/run.json') if read(p).get('announcement_id')==self.template['announcement_id'] and (p.parent/'parsed.json').exists() and (p.parent/'result.json').exists()),None)
            for name in ('parsed.json','result.json','export.json'):
                data=json.loads((src/name).read_text('utf-8').replace(self.template['announcement_id'],aid));write(folder/name,data)
            shutil.copy2(src/'result.xlsx',folder/'result.xlsx')
        return row
    def client(self):
        client=httpx.Client(base_url=self.url if hasattr(self,'url') else '',timeout=60,trust_env=False,headers={'X-FinParse':'1'});self.clients.append(client);return client
    def set_csrf(self,client,response):client.headers['X-CSRF-Token']=response.json()['csrf']
    def new_user(self,name):
        result=self.admin.post('/api/auth/users/create',json={'username':name,'password':self.password});assert result.status_code==200,result.text
        client=self.client();r=client.post('/api/auth/login',json={'username':name,'password':self.password});self.set_csrf(client,r)
        r=client.post('/api/auth/password',json={'old_password':self.password,'password':self.password+'!'});assert r.status_code==200,r.text
        r=client.post('/api/auth/login',json={'username':name,'password':self.password+'!'});self.set_csrf(client,r);return client
    def __exit__(self,*args):
        self.http.shutdown();self.http.server_close();self.thread.join()
        for c in self.clients:c.close()
        self.stack.close();self.temp.cleanup()
