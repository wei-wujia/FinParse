"""Repair HTTP acceptance in an isolated workspace; all inference is blocked."""
import copy
import json
import shutil
import time
import unittest
import uuid
from unittest.mock import patch
from pipeline import result_repairs as repairs,access_control as ac
from pipeline.common import ROOT,read,write,sha
from tests.access_sandbox import Sandbox


class ResultRepairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box=Sandbox();cls.s=cls.box.__enter__()
        cls.stack=__import__('contextlib').ExitStack()
        cls.stack.enter_context(patch.object(repairs,'ROOT',cls.s.root))
        cls.stack.enter_context(patch('pipeline.parser_regions.model_signature',return_value='isolated-existing-parser-weights'))
        cls.stack.enter_context(patch('pipeline.model_pool.CapabilityRouter.call',side_effect=AssertionError('Repair must not infer')))
        cls.stack.enter_context(patch('pipeline.ocr_worker.recognize',side_effect=AssertionError('Repair must not OCR'),create=True))
    @classmethod
    def tearDownClass(cls):
        cls.stack.close();cls.box.__exit__(None,None,None)
    def ctx(self,aid=None,client=None,rid=None):
        aid=aid or self.s.ids[0];client=client or self.s.a
        response=client.get('/api/result-repairs/context',params={'id':aid,'run':rid or 'run-'+aid})
        self.assertEqual(200,response.status_code,response.text);return response.json()
    def edits(self,ctx):
        return [{'record_id':e['record_id'],'values':{f['name']:None if e[f['name']] is None else e[f['name']]*100 if f['percent'] else e[f['name']] for f in ctx['fields']},
                 'null_reasons':copy.deepcopy(e['null_reasons']),
                 'sources':{f['name']:e['evidence'][f['name']]['block_ids'] for f in ctx['fields']},
                 'transaction_anchor':next((t['transaction_anchor'] for t in ctx.get('source_trace',[]) if t['record_id']==e['record_id']),None) or next((ev['table_location'].split('transaction_anchor=')[1].split(';')[0] for ev in e['evidence'].values() if 'transaction_anchor=' in ev['table_location']),'')}
                for e in ctx['payload']['events']]
    def request(self,ctx,events=None):return {'id':ctx['id'],'run':ctx['run'],'source_signature':ctx['source_signature'],'note':'按原文核对字段与证据','events':events if events is not None else self.edits(ctx)}
    def auto(self,ctx,client=None):
        client=client or self.s.a
        body={k:ctx[k] for k in ('id','run','source_signature')};body['request_id']=uuid.uuid4().hex
        r=client.post('/api/result-repairs/auto',json=body);self.assertEqual(202,r.status_code,r.text)
        for _ in range(100):
            out=client.get('/api/result-repairs/status',params={'operation_id':body['request_id']})
            self.assertEqual(200,out.status_code,out.text);value=out.json()
            if value['status']!='running':break
            time.sleep(.05)
        self.assertEqual('completed',value['status'],value)
        repeat=client.post('/api/result-repairs/auto',json=body)
        self.assertEqual(202,repeat.status_code,repeat.text);self.assertEqual(value['run_id'],repeat.json()['run_id'])
        return value
    def test_01_permissions_and_csrf(self):
        aid=self.s.ids[0];path='/api/result-repairs/context';params={'id':aid,'run':'run-'+aid}
        self.assertEqual(401,self.s.client().get(path,params=params).status_code)
        self.assertEqual(403,self.s.b.get(path,params=params).status_code)
        self.assertEqual(403,self.s.a.get(path,params={'id':self.s.ids[2],'run':'run-'+self.s.ids[2]}).status_code)
        self.assertEqual(403,self.s.admin.get(path,params={'id':self.s.training,'run':'run-'+self.s.training}).status_code)
        self.assertEqual(403,self.s.a.post('/api/result-repairs/check',json={},headers={'X-CSRF-Token':'bad'}).status_code)
        self.assertEqual(200,self.s.admin.get(path,params={'id':self.s.ids[2],'run':'run-'+self.s.ids[2]}).status_code)
        self.assertEqual(400,self.s.a.get(path,params={'id':aid,'run':'..'}).status_code)
    def test_02_manual_commit_idempotence_originals_preserved(self):
        ctx=self.ctx();folder=self.s.root/'runs'/ctx['run'];hashes={n:sha(folder/n) for n in ('run.json','parsed.json','result.json','result.xlsx')}
        r=self.s.a.post('/api/result-repairs/check',json=self.request(ctx));self.assertEqual(200,r.status_code,r.text)
        token=r.json()['operation_id'];r=self.s.a.post('/api/result-repairs/commit',json={'operation_id':token});self.assertEqual(200,r.status_code,r.text)
        value=r.json();self.assertEqual('completed',value['status']);self.assertEqual(0,value['new_api_calls'])
        second=self.s.a.post('/api/result-repairs/commit',json={'operation_id':token});self.assertEqual(value,second.json())
        self.assertEqual(hashes,{n:sha(folder/n) for n in hashes})
        new=self.s.root/'runs'/value['run_id'];info=read(new/'run.json');self.assertEqual('manual_correction',info['processing_origin']);self.assertEqual(ctx['run'],info['replay_of'])
        self.assertTrue((new/'result.xlsx').is_file());self.assertEqual('uploads',ac.run_scope(info))
        self.assertEqual(200,self.s.b.get('/files/runs/'+value['run_id']+'/export.json').status_code)
        self.assertEqual(403,self.s.b.get('/api/result-repairs/status',params={'operation_id':token}).status_code)
        # A shared view does not grant correction rights to another user.
        self.assertEqual(403,self.s.b.get('/api/result-repairs/context',params={'id':ctx['id'],'run':value['run_id']}).status_code)
    def test_03_forged_sources_missing_evidence_and_unknown_fields(self):
        ctx=self.ctx()
        for mode in ('foreign','missing','unknown','blank_reason','infinite'):
            edits=self.edits(ctx);e=edits[0]
            if mode=='foreign':e['sources']['event_type']=['other-document-block']
            if mode=='missing':e['sources']['event_type']=[]
            if mode=='unknown':e['values']['unexpected']=1
            if mode=='infinite':e['values']['pledged_shares']='1e9999'
            if mode=='blank_reason':e['values']['event_type']=None;e['sources']['event_type']=[];e['null_reasons']['event_type']=''
            r=self.s.a.post('/api/result-repairs/check',json=self.request(ctx,edits));self.assertEqual(400,r.status_code,r.text)
    def test_04_invalid_candidate_saved_as_failed_not_passed(self):
        ctx=self.ctx();edits=self.edits(ctx);edits[0]['values']['pledged_shares']=999999991
        r=self.s.a.post('/api/result-repairs/check',json=self.request(ctx,edits));self.assertEqual(200,r.status_code,r.text);self.assertFalse(r.json()['validation']['valid'])
        r=self.s.a.post('/api/result-repairs/commit',json={'operation_id':r.json()['operation_id']});self.assertEqual(200,r.status_code,r.text);self.assertEqual('quality_failed',r.json()['result_status'])
        data=self.s.a.get('/api/quality/summary').json();doc=next(d for d in data['documents'] if d['announcement_id']==ctx['id'])
        self.assertEqual(r.json()['run_id'],doc['run_id']);self.assertEqual('quality_failed',doc['status'])
    def test_05_stale_source_and_concurrent_check_rejected(self):
        ctx=self.ctx();body=self.request(ctx);r=self.s.a.post('/api/result-repairs/check',json=body);self.assertEqual(200,r.status_code,r.text);token=r.json()['operation_id']
        newer=self.s.seed_run(ctx['id'],'failed',rid='latest-race',time='2099-01-01T00:00:00+00:00')
        try:
            self.assertEqual(400,self.s.a.post('/api/result-repairs/commit',json={'operation_id':token}).status_code)
            self.assertEqual(400,self.s.a.post('/api/result-repairs/check',json=body).status_code)
        finally:shutil.rmtree(self.s.root/'runs'/newer['run_id'])
    def test_06_note_required_and_no_empty_events(self):
        ctx=self.ctx();body=self.request(ctx);body['note']='';self.assertEqual(400,self.s.a.post('/api/result-repairs/check',json=body).status_code)
        body=self.request(ctx,[]);self.assertEqual(400,self.s.a.post('/api/result-repairs/check',json=body).status_code)
    def test_07_session_revoked_operations_denied(self):
        c=self.s.new_user('repair_revoke');ctx=self.ctx(client=self.s.admin)
        r=self.s.admin.post('/api/result-repairs/check',json=self.request(ctx));token=r.json()['operation_id']
        self.assertEqual(403,c.post('/api/result-repairs/commit',json={'operation_id':token}).status_code)
        self.assertEqual(200,c.post('/api/auth/logout',json={}).status_code)
        self.assertEqual(401,c.get('/api/result-repairs/status',params={'operation_id':token}).status_code)
    def test_08_auto_recheck_without_new_requests(self):
        ctx=self.ctx();value=self.auto(ctx);self.assertEqual(0,value['new_api_calls']);self.assertEqual('completed',value['result_status'])
    def test_09_actual_failed_cases_in_isolation(self):
        metas=read(self.s.root/'data/uploads_manifest.json')
        for index,(rid,aid) in enumerate([
            ('2026-10-17T083147603195+0000-6a026b40','upload-a99019d8cab7753624fc'),
            ('2026-10-17T083235973070+0000-556d55f9','upload-e4d6f4c6170ff8265ddd')]):
            meta=next(d for d in read(ROOT/'data/uploads_manifest.json') if d['announcement_id']==aid)
            metas.append(meta);shutil.copy2(ROOT/'data/pdfs'/meta['filename'],self.s.root/'data/pdfs'/meta['filename'])
            shutil.copytree(ROOT/'runs'/rid,self.s.root/'runs'/rid)
            with ac.connect() as db:db.execute('INSERT INTO documents VALUES (?,?,?,?)',(aid,None,1,time.time()))
            write(self.s.root/'data/uploads_manifest.json',metas)
            ctx=self.ctx(aid,self.s.admin,rid)
            value=self.auto(ctx,self.s.admin);self.assertEqual('completed',value['result_status'],value)
            new=read(self.s.root/'runs'/value['run_id']/'result.json');self.assertEqual(len(ctx['payload']['events']),len(new['events']))
            if index==0:
                self.assertEqual('补充质押',new['events'][0]['event_type']);self.assertEqual(68305000,new['events'][0]['cumulative_pledged_shares'])
            else:self.assertEqual(2,len(new['events']))
    def test_10_removed_document_cannot_repair(self):
        from pipeline.operation_audit import set_removed
        aid=self.s.ids[1];set_removed(aid,True)
        try:self.assertEqual(400,self.s.b.get('/api/result-repairs/context',params={'id':aid,'run':'run-'+aid}).status_code)
        finally:set_removed(aid,False)
    def test_11_event_deletion_duplication_and_required_null_cannot_bypass(self):
        aid='upload-e4d6f4c6170ff8265ddd';ctx=self.ctx(aid,self.s.admin,'2026-10-17T083235973070+0000-556d55f9')
        edits=self.edits(ctx)
        for case in ('delete','duplicate','null_type'):
            changed=copy.deepcopy(edits)
            if case=='delete':changed.pop()
            if case=='duplicate':
                new=copy.deepcopy(changed[0]);new['record_id']='new-'+uuid.uuid4().hex;changed.append(new)
            if case=='null_type':
                changed[0]['values']['event_type']=None;changed[0]['sources']['event_type']=[];changed[0]['null_reasons']['event_type']='未披露本次事件类型'
            r=self.s.admin.post('/api/result-repairs/check',json=self.request(ctx,changed));self.assertEqual(200,r.status_code,r.text);self.assertFalse(r.json()['validation']['valid'],case)
    def test_12_auto_logout_before_publication_prevents_write(self):
        import threading
        ctx=self.ctx();c=self.s.client();login=c.post('/api/auth/login',json={'username':'user_a','password':self.s.password+'!'});self.s.set_csrf(c,login)
        gate=threading.Event();release=threading.Event();original=repairs.validate
        def held(*args,**kwargs):
            gate.set();release.wait(15);return original(*args,**kwargs)
        before={p.name for p in (self.s.root/'runs').iterdir()};oid=uuid.uuid4().hex
        with patch.object(repairs,'validate',side_effect=held):
            result=c.post('/api/result-repairs/auto',json={**{k:ctx[k] for k in ('id','run','source_signature')},'request_id':oid});self.assertEqual(202,result.status_code,result.text)
            self.assertTrue(gate.wait(10));self.assertEqual(200,c.post('/api/auth/logout',json={}).status_code);release.set()
            for _ in range(100):
                if oid not in repairs.ACTIVE:break
                time.sleep(.05)
        value=self.s.admin.get('/api/result-repairs/status',params={'operation_id':oid}).json();self.assertEqual('failed',value['status'],value)
        self.assertEqual(before,{p.name for p in (self.s.root/'runs').iterdir()})
    def test_13_commit_gap_recovery_does_not_duplicate_run(self):
        ctx=self.ctx();r=self.s.a.post('/api/result-repairs/check',json=self.request(ctx));oid=r.json()['operation_id']
        result=self.s.a.post('/api/result-repairs/commit',json={'operation_id':oid}).json()
        user=ac.authenticate(ac.COOKIE+'='+self.s.a.cookies.get(ac.COOKIE))
        saved=repairs.operation(user,oid);saved['status']='checked';saved.pop('run_id',None);repairs.store(saved)
        before={p.name for p in (self.s.root/'runs').iterdir()}
        recovered=self.s.a.post('/api/result-repairs/commit',json={'operation_id':oid})
        self.assertEqual(200,recovered.status_code,recovered.text);self.assertEqual(result['run_id'],recovered.json()['run_id'])
        self.assertEqual(before,{p.name for p in (self.s.root/'runs').iterdir()})
    def test_14_cross_page_units_and_supplementary_proof_stay_strict(self):
        from pipeline.table_graph import build
        rid='2026-10-17T083147603195+0000-6a026b40';doc=read(ROOT/'runs'/rid/'parsed.json')
        current,graph=build(doc);self.assertTrue(graph['links'])
        self.assertEqual('补充质押',graph['transactions'][0]['candidates']['event_type'][0]['expected_value'])
        broken=copy.deepcopy(doc)
        for p in broken['pages']:
            for b in p['blocks']:
                if b['block_id'].startswith('p1_table_2_'):b['text']=b['text'].replace('%','').replace('％','')
        _,bad=build(broken);self.assertFalse(bad['links']);self.assertEqual([],bad['transactions'][0]['candidates']['cumulative_pledged_shares'])
        broken=copy.deepcopy(doc)
        for p in broken['pages']:
            for b in p['blocks']:
                if b['block_id']=='p1_table_1_row_2_cell_7':b['text']='否'
        _,bad=build(broken);self.assertNotEqual('补充质押',bad['transactions'][0]['candidates']['event_type'][0].get('expected_value'))
    def test_15_partial_parse_cannot_be_forced_passed(self):
        ctx=self.ctx();path=self.s.root/'runs'/ctx['run']/'parsed.json';original=path.read_bytes();doc=read(path)
        doc['pages'][0]['parse_status']='partial_failure';write(path,doc)
        try:
            ctx=self.ctx();r=self.s.a.post('/api/result-repairs/check',json=self.request(ctx));self.assertEqual(200,r.status_code,r.text);self.assertFalse(r.json()['validation']['valid'])
            result=self.s.a.post('/api/result-repairs/commit',json={'operation_id':r.json()['operation_id']});self.assertEqual(200,result.status_code,result.text);self.assertEqual('partial_failure',result.json()['result_status'])
        finally:path.write_bytes(original)
    def test_16_interrupted_operation_stays_interrupted(self):
        ctx=self.ctx();uid=self.s.a.get('/api/auth/me').json()['user']['id'];oid=uuid.uuid4().hex
        repairs.store({'operation_id':oid,'actor_id':uid,'id':ctx['id'],'source_run':ctx['run'],'kind':'program_correction','status':'running','created_at':time.time(),'new_api_calls':0})
        r=self.s.a.get('/api/result-repairs/status',params={'operation_id':oid});self.assertEqual(200,r.status_code,r.text);self.assertEqual('interrupted',r.json()['status'])
    def test_17_bid_and_equity_manual_checks_use_same_contract(self):
        originals=read(ROOT/'data/uploads_manifest.json');metas=read(self.s.root/'data/uploads_manifest.json')
        from pipeline.result_repairs import latest
        original_latest=repairs.ROOT;repairs.ROOT=ROOT
        try:cases=[next((m,latest(m['announcement_id'])) for m in originals if m.get('doc_type')==kind and latest(m['announcement_id'])) for kind in ('bid','equity')]
        finally:repairs.ROOT=original_latest
        self.assertEqual({'bid','equity'},{m['doc_type'] for m,rid in cases})
        for meta,rid in cases:
            aid=meta['announcement_id'];metas.append(meta);write(self.s.root/'data/uploads_manifest.json',metas)
            shutil.copy2(ROOT/'data/pdfs'/meta['filename'],self.s.root/'data/pdfs'/meta['filename']);shutil.copytree(ROOT/'runs'/rid,self.s.root/'runs'/rid)
            with ac.connect() as db:db.execute('INSERT INTO documents VALUES (?,?,?,?)',(aid,None,1,time.time()))
            ctx=self.ctx(aid,self.s.admin,rid);r=self.s.admin.post('/api/result-repairs/check',json=self.request(ctx))
            self.assertEqual(200,r.status_code,r.text);self.assertTrue(r.json()['validation']['valid'],{'response':r.json(),'kind':meta['doc_type'],'original_validation':ctx['validation'],'source_trace':ctx['source_trace']})
            result=self.s.admin.post('/api/result-repairs/commit',json={'operation_id':r.json()['operation_id']});self.assertEqual(200,result.status_code,result.text);self.assertEqual('completed',result.json()['result_status'])

if __name__=='__main__':unittest.main()
