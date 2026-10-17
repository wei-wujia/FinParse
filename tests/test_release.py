import sys,copy,json,base64,sqlite3,tempfile,unittest
from contextlib import contextmanager
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.release_setup import install
install()
from pipeline.common import ROOT,read,sha,write
from pipeline.type_specs import fields,schema
from pipeline.catalog import import_pdf,catalog
from pipeline.release_guard import eligible
from pipeline.release_export import excel,roundtrip
from pipeline.release_pledge import check
from pipeline import jobs

class ReleaseTests(unittest.TestCase):
    @contextmanager
    def isolated_runtime(self):
        from unittest.mock import patch
        from pipeline.release_runner import CONFIG
        with tempfile.TemporaryDirectory(prefix='release-regression-',dir=ROOT/'cache') as folder:
            temporary=Path(folder).resolve()
            self.assertTrue(temporary.is_relative_to((ROOT/'cache').resolve()))
            config=copy.deepcopy(CONFIG)
            config['ocr']['cache_namespace']=temporary.relative_to(ROOT/'cache').as_posix()+'/parse'
            with patch('pipeline.jobs.ROOT',temporary),patch('pipeline.release_runner.ROOT',temporary),patch('pipeline.release_runner.CONFIG',config):
                yield temporary
    def test_field_contracts_21_18_22(self):
        self.assertEqual([21,18,22],[len(fields(k)) for k in ('pledge','bid','equity')])
    def test_independent_imports(self):
        from pipeline.release_doctor import run
        self.assertTrue(run()['self_contained_imports'])
    def test_sealed_document_loading(self):
        for r in read(ROOT/'config/evaluation-splits.json')['documents']:
            if r['legacy_split']=='test_candidate' or r['effective_split']=='quarantined':
                with self.assertRaises(PermissionError):eligible(r['announcement_id'])
    def test_sealed_renaming_hash_guard(self):
        rows=read(ROOT/'config/evaluation-splits.json')['documents'];r=next(x for x in rows if x['legacy_split']=='test_candidate')
        # Actual sealed PDF is never loaded. Inject a signature into the denylist
        # to test renaming resistance on an already permitted training PDF.
        from unittest.mock import patch
        data=(ROOT/'data/pdfs'/catalog()[0]['filename']).read_bytes()
        original=read
        def fixture(path):
            v=original(path)
            if Path(path).name=='evaluation-splits.json':
                v=copy.deepcopy(v);v['documents'][v['documents'].index(next(x for x in v['documents'] if x['announcement_id']==r['announcement_id']))]['sha256']=__import__('hashlib').sha256(data).hexdigest()
            return v
        with patch('pipeline.catalog.read',side_effect=fixture):
            with self.assertRaises(PermissionError):import_pdf('renamed.pdf',base64.b64encode(data).decode(),'pledge')
    def test_upload_dedup_and_type(self):
        m=catalog()[0];data=base64.b64encode((ROOT/'data/pdfs'/m['filename']).read_bytes()).decode()
        self.assertTrue(import_pdf('copied.pdf',data,m['doc_type'])['deduplicated'])
        with self.assertRaises(ValueError):import_pdf('copied.pdf',data,'bid' if m['doc_type']!='bid' else 'equity')
    def test_invalid_pdf(self):
        with self.assertRaises(ValueError):import_pdf('x.pdf',base64.b64encode(b'not pdf').decode(),'pledge')
    def test_invalid_base64(self):
        with self.assertRaises(ValueError):import_pdf('x.pdf','bad?!','pledge')
    def test_native_only_scan_is_not_complete_success(self):
        from pipeline.parser import parse
        with self.isolated_runtime() as folder:
            d=parse('1225426711',False,cache_namespace=folder.relative_to(ROOT/'cache').as_posix()+'/native')
        self.assertEqual('partial_failure',d['status'])
        self.assertTrue(any(p['parse_status']=='ocr_required' for p in d['pages']))
    def test_catalog_excludes_sealed_and_absent_files(self):
        for r in catalog():
            self.assertNotIn(r['effective_split'],('test_candidate','quarantined'));self.assertTrue((ROOT/'data/pdfs'/r['filename']).exists())
    def test_ledger_baseline_preserved(self):
        baseline=read(ROOT/'provenance/ledger-baseline.json')['rows']
        with sqlite3.connect(ROOT/'runs/free_token_ledger.sqlite') as db:current={r[0]:list(r) for r in db.execute('select * from requests')}
        self.assertEqual(301,len(baseline));self.assertTrue(all(current[r[0]]==r for r in baseline))
    def test_job_recovery_and_success_skip(self):
        with self.isolated_runtime():
            j=jobs.create(['1225278254'],'rules');j['status']='running';j['items'][0].update(status='completed',run_id='preserved');write(jobs.job_path(j['job_id']),j)
            jobs.recover();recovered=read(jobs.job_path(j['job_id']));self.assertEqual('interrupted',recovered['status']);self.assertEqual('completed',recovered['items'][0]['status'])
            from unittest.mock import patch
            with patch('pipeline.jobs.run',side_effect=AssertionError('成功项不可重复')):jobs.work(j['job_id'])
            self.assertEqual('completed',read(jobs.job_path(j['job_id']))['status'])
    def test_paths_reject_escape(self):
        with self.assertRaises(ValueError):jobs.job_path('../escape')
    def test_portable_export_exact_and_formula_injection(self):
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory(dir=ROOT/'cache') as t:
            folder=Path(t);e={'record_id':'row1','project_name':'=HYPERLINK("bad")','null_reasons':{'project_name':None},'evidence':{'project_name':{'page':[1],'block_ids':['p1x'],'quotes':['literal']}}}
            d={'document':{'announcement_id':'development','doc_type':'bid'},'events':[e],'fields':['project_name']}
            write(folder/'export.json',{'fields':['project_name'],'documents':[d]});excel(folder);self.assertTrue(roundtrip(folder)['exact_roundtrip'])
            wb=load_workbook(folder/'result.xlsx');self.assertEqual('s',wb['字段与证据']['F2'].data_type);wb.close()
    def test_simulation_does_not_call_real_API(self):
        from unittest.mock import patch
        from pipeline.release_runner import run
        with self.isolated_runtime() as isolated,patch('pipeline.model_pool_v1425.CapabilityRouter.call',side_effect=AssertionError('模拟不发HTTP')):
            r=run('1225278254','ocr_llm');self.assertEqual('quality_failed',r['status']);self.assertEqual(0,r['new_api_calls'])
            self.assertTrue(read(isolated/'runs'/r['run_id']/'validation.json')['business']['errors'])
    def test_simulation_three_type_contracts(self):
        from pipeline.release_runner import run
        from unittest.mock import patch
        with self.isolated_runtime() as isolated,patch('pipeline.model_pool_v1425.CapabilityRouter.call',side_effect=AssertionError('模拟不发HTTP')):
            for aid,kind in [('1225278254','pledge'),('1225394397','bid'),('1225570875','equity')]:
                r=run(aid,'ocr_llm');self.assertEqual('quality_failed',r['status']);self.assertEqual(0,r['new_api_calls'])
                result=read(isolated/'runs'/r['run_id']/'result.json');self.assertEqual(fields(kind),result['fields']);self.assertEqual([],result['events'])
    def test_mock_invalid_json_and_fabrication_rejected(self):
        from pipeline.release_runner import run
        with self.isolated_runtime():
            for scenario in ('invalid_json','missing_field','fake_evidence','refusal','timeout'):
                r=run('1225278254','ocr_llm',scenario);self.assertEqual('failed',r['status']);self.assertEqual(0,r['new_api_calls'])
    def test_latest_focal_history_source_rule(self):
        from pipeline.protocol_v1425 import prepare_document
        d=read(ROOT/'history/1223056482/parsed.json');out=prepare_document(d,'bid')
        self.assertEqual(0,out['disclosed_focal_scope_v150']['events_current_bid']);self.assertFalse(out.get('contextual_transactions_v1423'))
    def test_latest_plan_views_and_currency_refs(self):
        from pipeline.protocol_v1425 import source_contract
        d=read(ROOT/'history/1225384323/parsed.json');c=source_contract(d,'equity')
        self.assertEqual(8,len(c['independent_source_views']));self.assertIn('p2_line_14',c['plan_currency_intro_source_ids'])
    def pledge_doc(self):
        # Reparse permitted training PDF; no labels or sealed inputs.
        from pipeline.parser import parse
        from pipeline.table_graph import enrich
        return enrich(parse('1225278254',False))
    def test_split_completed_clause_bound_to_same_subject(self):
        from pipeline.release_pledge_relations import enrich
        d=enrich(self.pledge_doc());r=d['table_structure']['transactions'][0]
        c=r['candidates']['event_status'][-1]
        self.assertEqual('explicit_completed_clause_same_named_subject_above_transaction',c['method']);self.assertIn('p1_line_8',c['data_ids'])
    def test_other_subject_cannot_prove_completion(self):
        from pipeline.release_pledge_relations import enrich
        d=self.pledge_doc();d['table_structure']['transactions'][0]['shareholder']='不同股东';n=len(d['table_structure']['transactions'][0]['candidates']['event_status'])
        self.assertEqual(n,len(enrich(d)['table_structure']['transactions'][0]['candidates']['event_status']))
    def test_planned_clause_not_actual_completion(self):
        from pipeline.release_pledge_relations import enrich
        d=self.pledge_doc();n=len(d['table_structure']['transactions'][0]['candidates']['event_status'])
        for p in d['pages']:
            for b in p['blocks']:b['text']=b['text'].replace('办理了质押','计划办理质押')
        self.assertEqual(n,len(enrich(d)['table_structure']['transactions'][0]['candidates']['event_status']))
    def test_remote_clause_cannot_link_to_row(self):
        from pipeline.release_pledge_relations import enrich
        d=self.pledge_doc();n=len(d['table_structure']['transactions'][0]['candidates']['event_status'])
        anchor=d['table_structure']['transactions'][0]['anchor']
        for p in d['pages']:
            for b in p['blocks']:
                if b['block_id']==anchor:b['bbox']=[b['bbox'][0],800,b['bbox'][2],820]
        self.assertEqual(n,len(enrich(d)['table_structure']['transactions'][0]['candidates']['event_status']))
    def equity_current(self):
        d=read(ROOT/'history/1225570875/parsed.json')
        p=copy.deepcopy(next(r for r in read(ROOT/'history/index.json')['documents'] if r['announcement_id']=='1225570875')['stages']['verified']['payload'])
        e=p['events'][0]
        e['currency']=None;e['null_reasons']['currency']='日期用例不测试币种';e['evidence']['currency']={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'缺失'}
        for f in ('date_start','date_end'):e[f]=None;e['null_reasons'][f]='模型漏标日期'
        return d,p
    def test_explicit_single_actual_day_normalized_without_calculation(self):
        from pipeline.release_source_program import apply
        d,p=self.equity_current();out,c=apply(p,d,'equity')
        self.assertEqual(['2026-09-15','2026-09-15'],[out['events'][0][f] for f in ('date_start','date_end')]);self.assertEqual(2,len(c));self.assertIsNone(p['events'][0]['date_start'])
    def test_conditional_date_not_normalized(self):
        from pipeline.release_source_program import apply
        d,p=self.equity_current();p['events'][0]['date_kind']='条件日期';out,c=apply(p,d,'equity');self.assertFalse(c);self.assertIsNone(out['events'][0]['date_start'])
    def test_other_subject_cannot_borrow_date(self):
        from pipeline.release_source_program import apply
        d,p=self.equity_current();p['events'][0]['subject_name']='陌生主体';out,c=apply(p,d,'equity');self.assertFalse(c)
    def test_yuan_per_share_does_not_prove_CNY(self):
        from pipeline.release_source_program import apply
        d,p=self.equity_current();e=p['events'][0];e['date_kind']='条件日期';e['currency']='CNY';e['null_reasons']['currency']=None
        b=next(b for page in d['pages'] for b in page['blocks'] if b['block_id']=='p1_table_1_row_1_cell_5')
        e['evidence']['currency']={'page':[1],'block_ids':[b['block_id']],'quotes':[b['text']],'table_location':'','status':'测试'}
        out,c=apply(p,d,'equity');self.assertIsNone(out['events'][0]['currency']);self.assertEqual('CNY',p['events'][0]['currency']);self.assertEqual(['currency'],[x['field'] for x in c])
    def test_explicit_RMB_currency_remains(self):
        from pipeline.release_source_program import apply
        d,p=self.equity_current();e=p['events'][0];e['date_kind']='条件日期';e['currency']='CNY';e['null_reasons']['currency']=None
        b=next(b for page in d['pages'] for b in page['blocks'] if b['block_id']=='p1_table_1_row_1_cell_5');b['text']='减持均价（人民币元/股）'
        e['evidence']['currency']={'page':[1],'block_ids':[b['block_id']],'quotes':[b['text']],'table_location':'','status':'测试'}
        out,c=apply(p,d,'equity');self.assertEqual('CNY',out['events'][0]['currency']);self.assertFalse(c)

if __name__=='__main__':unittest.main(verbosity=2)
