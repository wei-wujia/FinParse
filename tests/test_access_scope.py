import base64,hashlib,json,sqlite3,time,unittest
from unittest.mock import patch
from pipeline import access_control as ac,retrieval as r,operation_audit as audit,upload_sources
from pipeline.common import read,write
from tests.access_sandbox import Sandbox,ISOLATED_REQUEST
from tests.test_retrieval import response,offline_config
from pipeline.retrieval_transport import Client

class AccessScopeHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.box=Sandbox();cls.s=cls.box.__enter__()
    @classmethod
    def tearDownClass(cls):cls.box.__exit__(None,None,None)
    def test_01_login_required_every_sensitive_surface(self):
        c=self.s.client()
        for path in ('/api/catalog','/api/status','/api/runs','/api/quality/summary','/api/audit','/api/retrieval/status','/files/reports/training.json'):
            self.assertEqual(401,c.get(path).status_code,path)
        self.assertEqual(200,c.get('/').status_code)
        self.assertFalse(c.get('/api/auth/me').json()['user'])
        self.assertEqual(403,c.get('/api/auth/me',headers={'Host':'attacker.invalid'}).status_code)
    def test_02_real_cookie_csrf_and_password_parameters(self):
        c=self.s.client();result=c.post('/api/auth/login',json={'username':'admin_fixture','password':self.s.password})
        cookie=result.headers['set-cookie'];self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=Strict',cookie)
        self.assertEqual(403,c.post('/api/auth/users/create',json={'username':'bad','password':self.s.password}).status_code)
        result=c.post('/api/auth/login',json={'username':'admin_fixture','password':self.s.password},headers={'Origin':'http://attacker.invalid'})
        self.assertEqual(403,result.status_code)
        with ac.connect() as db:encoded=db.execute('SELECT password FROM users LIMIT 1').fetchone()[0]
        self.assertNotIn(self.s.password,encoded);self.assertTrue(encoded.startswith('scrypt$'))
        a=ac.password_hash(self.s.password);b=ac.password_hash(self.s.password);self.assertNotEqual(a,b);self.assertTrue(ac.password_ok(self.s.password,a))
    def test_02_short_passwords_create_change_reset_and_login(self):
        for invalid in ('','x'*129,None):
            with self.assertRaises(ValueError):ac.password_hash(invalid)
        created=self.s.admin.post('/api/auth/users/create',json={'username':'short_password_user','password':'abc123'})
        self.assertEqual(200,created.status_code,created.text);uid=created.json()['id']
        c=self.s.client();login=c.post('/api/auth/login',json={'username':'short_password_user','password':'abc123'})
        self.assertEqual(200,login.status_code);self.s.set_csrf(c,login)
        self.assertEqual(200,c.post('/api/auth/password',json={'old_password':'abc123','password':'abcd'}).status_code)
        self.assertEqual(401,c.get('/api/catalog').status_code)
        login=c.post('/api/auth/login',json={'username':'short_password_user','password':'abcd'})
        self.assertEqual(200,login.status_code);self.s.set_csrf(c,login)
        reset=self.s.admin.post('/api/auth/users/update',json={'id':uid,'password':'12'})
        self.assertEqual(200,reset.status_code,reset.text);self.assertEqual(401,c.get('/api/catalog').status_code)
        login=c.post('/api/auth/login',json={'username':'short_password_user','password':'12'})
        self.assertEqual(200,login.status_code);self.s.set_csrf(c,login)
        self.assertEqual(200,c.post('/api/auth/password',json={'old_password':'12','password':'1'}).status_code)
        self.assertEqual(200,c.post('/api/auth/login',json={'username':'short_password_user','password':'1'}).status_code)
        self.assertEqual(200,c.post('/api/auth/login',json={'username':'admin_fixture','password':self.s.password}).status_code)
    def test_03_shared_reads_owned_edits_legacy_admin_only(self):
        for c in (self.s.a,self.s.b):
            rows=c.get('/api/catalog').json()['available'];self.assertEqual(set(self.s.ids),{d['announcement_id'] for d in rows})
            self.assertNotIn(self.s.training,json.dumps(c.get('/api/runs').json()))
        rows={d['announcement_id']:d for d in self.s.a.get('/api/catalog').json()['available']}
        self.assertTrue(rows[self.s.ids[0]]['can_modify']);self.assertFalse(rows[self.s.ids[1]]['can_modify']);self.assertFalse(rows[self.s.ids[2]]['can_modify'])
        self.assertEqual(403,self.s.b.post('/api/document-delete',json={'id':self.s.ids[0]}).status_code)
        self.assertEqual(403,self.s.a.post('/api/document-type',json={'id':self.s.ids[2],'doc_type':'bid','revision':1}).status_code)
        self.assertEqual(403,self.s.a.get('/api/auth/users').status_code)
    def test_04_training_direct_links_denied(self):
        aid=self.s.training;rid='run-'+aid
        paths=[f'/api/document?id={aid}&run={rid}',f'/api/page?id={aid}&run={rid}&page=1',f'/api/parse-image?id={aid}&run={rid}&page=1',f'/files/runs/{rid}/run.json','/files/reports/training.json','/api/quality/summary?scope=training','/api/quality/snapshot?scope=training','/api/quality/export?scope=training','/api/retrieval/status?scope=training',f'/api/retrieval/source?id={aid}','/api/project/current','/api/release/summary','/api/closure/summary']
        for path in paths:self.assertIn(self.s.a.get(path).status_code,(403,404),path)
        for path in [f'/files/data/pages/{self.s.ids[0]}/%2e%2e/{aid}/p-1.png',f'/files/runs/{rid}/%2e%2e/{rid}/run.json',f'/files/runs/run-{self.s.ids[0]}/http-response.json']:
            self.assertIn(self.s.a.get(path).status_code,(403,404),path)
    def test_05_quality_latest_failure_export_and_missing(self):
        failed=self.s.seed_run(self.s.ids[0],'failed',False,rid='newest-failure',time='2026-10-16T01:00:00+00:00')
        try:
            value=self.s.a.get('/api/quality/snapshot').json();self.assertIn('record',value,value)
            self.assertFalse(value['current_usage']['available'])  # Absent ledgers never become a claimed zero-use total.
            d=value['record']['data'];self.assertEqual('uploads',d['scope']['namespace']);self.assertIsNone(d['independent_accuracy'])
            docs={d['announcement_id']:d for d in d['documents']}
            self.assertEqual('newest-failure',docs[self.s.ids[0]]['run_id']);self.assertEqual('failed',docs[self.s.ids[0]]['status'])
            self.assertEqual('not_run',docs[self.s.ids[3]]['status']);self.assertEqual('missing_result',docs[self.s.ids[4]]['status']);self.assertEqual('completed',docs[self.s.ids[4]]['original_run_status'])
            rid=value['record']['record_id'];self.assertEqual(d,self.s.a.get('/api/quality/export',params={'snapshot_record':rid}).json())
            content=self.s.a.get('/api/quality/export',params={'snapshot_record':rid,'format':'xlsx'}).content;self.assertTrue(content.startswith(b'PK'))
            import io
            from openpyxl import load_workbook
            wb=load_workbook(io.BytesIO(content));self.assertIn('待处理问题',wb.sheetnames);self.assertIn('字段检查',wb.sheetnames)
            self.assertEqual(set(docs),{r[0] for r in wb['上传质量记录'].iter_rows(min_row=4,values_only=True)});wb.close()
            self.assertEqual(rid,self.s.a.get('/api/quality/snapshot').json()['record']['record_id'])
            self.assertGreaterEqual(self.s.a.get('/api/quality/export',params={'snapshot_record':rid,'mode':'rules'}).status_code,400)
            snapshot=self.s.root/'quality/uploads/snapshots'/(rid+'.json');saved=snapshot.read_bytes();bad=read(snapshot);bad['data']['processing']['status_counts']['completed']=999;write(snapshot,bad)
            self.assertEqual(400,self.s.a.get('/api/quality/export',params={'snapshot_record':rid}).status_code)
            repaired=self.s.a.get('/api/quality/snapshot').json()['record'];self.assertNotEqual(999,repaired['data']['processing']['status_counts'].get('completed'));snapshot.write_bytes(saved)
            filtered=self.s.a.get('/api/quality/summary?mode=rules').json();self.assertEqual([],filtered['documents'])
        finally:
            # Explicit fixture directory, under the sandbox; no production data touched.
            path=self.s.root/'runs/newest-failure';self.assertEqual(path.parent,self.s.root/'runs');__import__('shutil').rmtree(path)
    def test_06_task_scope_and_resume_ownership(self):
        self.assertTrue(self.s.a.get('/api/status').json()['jobs'][0]['can_resume'])
        self.assertFalse(self.s.b.get('/api/status').json()['jobs'][0]['can_resume'])
        self.assertEqual(403,self.s.b.post('/api/resume',json={'job_id':'1'*32}).status_code)
        self.assertEqual(404,self.s.a.post('/api/jobs',json={'ids':[self.s.training],'mode':'rules'}).status_code)
        with patch('pipeline.jobs.start',side_effect=lambda jid:read(self.s.root/'jobs'/jid/'job.json')):
            result=self.s.b.post('/api/jobs',json={'ids':[self.s.ids[2]],'mode':'rules'});self.assertEqual(202,result.status_code,result.text)
        jid=result.json()['job_id'];job=read(self.s.root/'jobs'/jid/'job.json');self.assertEqual('uploads',ac.job_context(job)['scope']);self.assertEqual(self.s.b.get('/api/auth/me').json()['user']['id'],ac.job_context(job)['owner_id'])
        self.assertEqual(403,self.s.a.post('/api/resume',json={'job_id':jid}).status_code)
    def test_07_logout_disable_reset_and_first_password_change(self):
        c=self.s.new_user('user_revoke');uid=c.get('/api/auth/me').json()['user']['id']
        self.assertEqual(200,self.s.admin.post('/api/auth/users/update',json={'id':uid,'disabled':True}).status_code)
        self.assertEqual(401,c.get('/api/catalog').status_code)
        self.s.admin.post('/api/auth/users/update',json={'id':uid,'disabled':False,'password':self.s.password})
        result=c.post('/api/auth/login',json={'username':'user_revoke','password':self.s.password});self.s.set_csrf(c,result)
        self.assertEqual(428,c.get('/api/catalog').status_code)
        self.assertEqual(200,c.post('/api/auth/password',json={'old_password':self.s.password,'password':self.s.password+'changed'}).status_code)
        self.assertEqual(401,c.get('/api/catalog').status_code)
        c=self.s.client();result=c.post('/api/auth/login',json={'username':'admin_fixture','password':self.s.password});self.s.set_csrf(c,result)
        self.assertEqual(200,c.post('/api/auth/logout',json={}).status_code);self.assertEqual(401,c.get('/api/catalog').status_code)
    def test_08_session_idle_absolute_and_polling(self):
        c=self.s.client();result=c.post('/api/auth/login',json={'username':'admin_fixture','password':self.s.password});self.s.set_csrf(c,result)
        token=hashlib.sha256(c.cookies.get(ac.COOKIE).encode()).hexdigest()
        with ac.connect() as db:db.execute('UPDATE sessions SET last_seen=? WHERE token=?',(time.time()-100,token));before=db.execute('SELECT last_seen FROM sessions WHERE token=?',(token,)).fetchone()[0]
        c.get('/api/status')
        with ac.connect() as db:self.assertEqual(before,db.execute('SELECT last_seen FROM sessions WHERE token=?',(token,)).fetchone()[0]);db.execute('UPDATE sessions SET last_seen=? WHERE token=?',(time.time()-1801,token))
        self.assertEqual(401,c.get('/api/catalog').status_code)
        result=c.post('/api/auth/login',json={'username':'admin_fixture','password':self.s.password});token=hashlib.sha256(c.cookies.get(ac.COOKIE).encode()).hexdigest()
        with ac.connect() as db:db.execute('UPDATE sessions SET created_at=? WHERE token=?',(time.time()-28801,token))
        self.assertEqual(401,c.get('/api/catalog').status_code)
    def test_09_login_throttle_and_no_registration(self):
        c=self.s.client()
        for _ in range(5):self.assertEqual(401,c.post('/api/auth/login',json={'username':'unknown_user','password':'incorrect'}).status_code)
        self.assertEqual(429,c.post('/api/auth/login',json={'username':'unknown_user','password':'incorrect'}).status_code)
        self.assertEqual(403,self.s.admin.post('/api/auth/setup',json={'username':'second_admin','password':self.s.password}).status_code)
        self.assertEqual(401,self.s.client().post('/api/register',json={'username':'open_registration'}).status_code)
    def test_10_incremental_upload_retrieval_namespace_and_cache(self):
        docs=upload_sources.documents();self.assertNotIn(self.s.ids[3],[d['announcement_id'] for d in docs])
        cl=Client(self.s.root/'retrieval',offline_config(),response,lambda _:None)
        cl.request=ISOLATED_REQUEST.__get__(cl,Client)
        with r.workspace('uploads'):
            manifest=r.build(client=cl);self.assertEqual('uploads',manifest['namespace'])
            before=cl.summary();r.build(client=cl);self.assertEqual(before,cl.summary())
            found=r.search('股权质押',mode='keyword',client=cl);self.assertTrue(found['candidates']);self.assertTrue(all(c['announcement_id'] in self.s.ids for c in found['candidates']))
            self.assertEqual('query_cache',r.search('股权质押',mode='keyword',client=cl)['cache_source'])
            self.assertEqual(json.loads(json.dumps(found)),r.exported(found['search_id']))
        self.assertGreaterEqual(self.s.a.get('/api/retrieval/export',params={'scope':'training','id':found['search_id']}).status_code,400)
        self.assertGreaterEqual(self.s.a.get('/api/retrieval/source',params={'id':self.s.training}).status_code,400)
        with r.workspace('uploads'):
            with self.assertRaises(PermissionError):r.search('股权质押',{'announcement_id':self.s.training},mode='keyword',client=cl)
        from pipeline.catalog import catalog
        rows=[{**d,'display_identity':{'company':'测试企业','sec_code':'000777'}} for d in catalog()]
        with patch('pipeline.catalog.catalog',return_value=rows),r.workspace('uploads'):
            self.assertTrue(all(d['sec_code']=='000777' for d in upload_sources.documents()))
            found=r.search('股权质押',{'sec_code':'000777'},mode='keyword',client=cl)
            self.assertTrue(found['candidates']);self.assertTrue(all(c['company']=='测试企业' and c['sec_code']=='000777' for c in found['candidates']))
    def test_11_removed_overview_excludes_history_survives_and_audit_actor(self):
        aid=self.s.ids[1];original=read(self.s.root/'runs'/('run-'+aid)/'run.json')
        result=self.s.b.post('/api/document-delete',json={'id':aid});self.assertEqual(200,result.status_code,result.text)
        try:
            self.assertNotIn(aid,[d['announcement_id'] for d in self.s.a.get('/api/quality/summary').json()['documents']])
            self.assertEqual(200,self.s.a.get('/files/runs/run-'+aid+'/run.json').status_code)
            self.assertEqual(original,read(self.s.root/'runs'/('run-'+aid)/'run.json'))
            rows=self.s.a.get('/api/audit/export').json()['rows'];deleted=next(x for x in rows if x['action']=='delete' and x['outcome']=='success')
            self.assertEqual('user_b',deleted['actor']);self.assertTrue(deleted['actor_id'])
            self.assertFalse(any(x['action'].startswith('account_') for x in rows))
            self.assertTrue(any(x['action'].startswith('account_') for x in self.s.admin.get('/api/audit/export').json()['rows']))
            with r.workspace('uploads'):
                if (r.folder()/'active.json').exists():self.assertNotIn(aid,[x['announcement_id'] for x in r.search('股权质押',mode='keyword')['candidates']])
        finally:audit.set_removed(aid,False)

    def test_12_duplicate_training_upload_does_not_grant_training_runs(self):
        m=self.s.training_meta;path=self.s.root/'config/evaluation-splits.json';before=read(path)
        write(path,{'documents':[{**m,'effective_split':'train','legacy_split':'train'}]})
        try:
            payload={'filename':m['filename'],'base64':base64.b64encode((self.s.root/'data/pdfs'/m['filename']).read_bytes()).decode(),'doc_type':'auto'}
            first=self.s.a.post('/api/upload',json=payload);self.assertEqual(201,first.status_code,first.text);value=first.json()
            self.assertNotEqual(self.s.training,value['announcement_id']);self.assertTrue(value['can_modify'])
            second=self.s.b.post('/api/upload',json=payload);self.assertEqual(201,second.status_code,second.text);self.assertTrue(second.json()['deduplicated']);self.assertFalse(second.json()['can_modify'])
            self.assertEqual(404,self.s.a.get('/files/runs/run-'+self.s.training+'/run.json').status_code)
            self.assertEqual(200,self.s.a.post('/api/document-delete',json={'id':value['announcement_id']}).status_code)
            self.assertEqual(403,self.s.b.post('/api/upload',json=payload).status_code)
            self.assertTrue(self.s.a.post('/api/upload',json=payload).json()['restored'])
        finally:write(path,before)

    def test_13_uploaded_partial_regions_and_unknown_bounds(self):
        meta={'announcement_id':'sample','sha256':'a','source_parse_sha256':'b','title':'标题','doc_type':'pledge'}
        parsed={'pages':[{'page':1,'width':100,'height':100,'parse_status':'partial_failure','regions':[{'region_id':1,'required':True,'status':'failed','bbox':[0,0,40,40]}],'blocks':[{'page':1,'block_id':'failed','bbox':[0,0,20,20],'text':'失败内容','block_type':'line'},{'page':1,'block_id':'safe','bbox':[50,50,90,90],'text':'有效内容','block_type':'line'}]}]}
        with r.workspace('uploads'):
            chunks,omitted=r.slices(meta,parsed);self.assertTrue(chunks);self.assertEqual('有效内容',chunks[0]['text']);self.assertTrue(omitted)
            parsed['pages'][0]['regions'][0].pop('bbox');self.assertFalse(r.slices(meta,parsed)[0])

    def test_14_auto_index_handles_new_source_and_uncertain_failure_once(self):
        with r.workspace('uploads'):
            model={'model':'isolated-next','dimension':2}
            with patch.object(r,'Client') as factory,patch.object(r,'build',side_effect=RuntimeError('发送不确定')) as build:
                factory.return_value.selected.return_value=model
                first=r.reconcile_index();second=r.reconcile_index();self.assertEqual('failed',first['state']);self.assertEqual('blocked',second['state']);self.assertEqual(1,build.call_count)
            new=self.s.seed_run(self.s.ids[3],'completed',rid='new-source-upload',time='2026-10-16T02:00:00+00:00')
            with patch.object(r,'Client') as factory,patch.object(r,'build',return_value={'model':'isolated-next','generation':'new-generation'}) as build:
                factory.return_value.selected.return_value=model
                self.assertEqual('completed',r.reconcile_index()['state']);self.assertEqual(1,build.call_count)

    def test_15_run_mapping_uses_task_scope_and_initiator(self):
        j=read(self.s.root/'jobs'/('1'*32)/'job.json');ac.register_run('registered-run',self.s.ids[0],j['job_id'])
        with ac.connect() as db:
            row=db.execute('SELECT * FROM runs WHERE id=?',('registered-run',)).fetchone();self.assertEqual('uploads',row['scope']);self.assertEqual(ac.job_context(j)['owner_id'],row['owner_id'])

    def test_16_concurrent_dedup_preserves_first_uploader(self):
        import concurrent.futures,threading
        m=self.s.training_meta;data=(self.s.root/'data/pdfs'/m['filename']).read_bytes();aid='upload-'+hashlib.sha256(data).hexdigest()[:20]
        manifest=self.s.root/'data/uploads_manifest.json';write(manifest,[d for d in read(manifest) if d['announcement_id']!=aid])
        with ac.connect() as db:db.execute('DELETE FROM documents WHERE id=?',(aid,))
        entered=threading.Event();release=threading.Event();original=ac.register_upload
        def delayed(announcement,user,root=None):
            if user['username']=='user_a':entered.set();release.wait(3)
            return original(announcement,user,root)
        payload={'filename':m['filename'],'base64':base64.b64encode(data).decode()}
        with patch.object(ac,'register_upload',side_effect=delayed),concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(self.s.a.post,'/api/upload',json=payload);self.assertTrue(entered.wait(4))
            second=pool.submit(self.s.b.post,'/api/upload',json=payload);time.sleep(.1);self.assertFalse(second.done());release.set()
            a=first.result();b=second.result();self.assertEqual(201,a.status_code,a.text);self.assertEqual(201,b.status_code,b.text);self.assertTrue(a.json()['can_modify']);self.assertFalse(b.json()['can_modify'])

    def test_17_concurrent_legacy_migration_is_idempotent(self):
        import concurrent.futures,tempfile
        from pathlib import Path
        parent=self.s.root.parent
        with tempfile.TemporaryDirectory(prefix='v1641-migration-',dir=parent) as name:
            root=Path(name);self.assertEqual(parent,root.parent);write(root/'data/uploads_manifest.json',[{'announcement_id':'legacy-one'},{'announcement_id':'legacy-two'}])
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(lambda _:ac.initialize(root),range(20)))
            with ac.connect(root) as db:
                self.assertEqual(2,db.execute('SELECT count(*) FROM documents').fetchone()[0]);self.assertEqual(1,db.execute('SELECT count(*) FROM migrations').fetchone()[0]);self.assertFalse(db.execute('SELECT 1 FROM documents WHERE owner_id IS NOT NULL').fetchone())

    def test_18_shared_review_pages_exports_and_own_correction(self):
        aid=self.s.ids[0];rid='run-'+aid;folder=self.s.root/'runs'/rid
        original={p.name:p.read_bytes() for p in folder.iterdir() if p.is_file()}
        meta=next(d for d in self.s.a.get('/api/catalog').json()['available'] if d['announcement_id']==aid)
        corrected=self.s.a.post('/api/document-type',json={'id':aid,'doc_type':'pledge','revision':meta.get('classification',{}).get('revision',0)})
        self.assertEqual(200,corrected.status_code,corrected.text)
        for client in (self.s.a,self.s.b):
            review=client.get('/api/document',params={'id':aid,'run':rid});self.assertEqual(200,review.status_code,review.text[:200]);self.assertEqual(aid,review.json()['result']['document']['announcement_id'])
            page=client.get('/api/page',params={'id':aid,'run':rid,'page':1});self.assertEqual(200,page.status_code,page.text[:80] if page.status_code!=200 else '');self.assertTrue(page.content.startswith(b'\x89PNG'))
            self.assertEqual(200,client.get('/files/runs/'+rid+'/export.json').status_code);self.assertTrue(client.get('/files/runs/'+rid+'/result.xlsx').content.startswith(b'PK'))
        self.assertEqual(original,{p.name:p.read_bytes() for p in folder.iterdir() if p.is_file()})

if __name__=='__main__':unittest.main(verbosity=2)
