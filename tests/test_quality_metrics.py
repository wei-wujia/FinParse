import copy,io,json,sys,tempfile,unittest,sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline import quality_metrics as qm
from pipeline.common import ROOT,read,sha
from pipeline.type_specs import fields

def fixture():
    e={f:None for f in fields('bid')};e.update(record_id='E1',null_reasons={f:'原文没有披露本字段，保留为空' for f in fields('bid')},evidence={})
    for f,v in [('amount',0),('project_name','项目甲')]:
        e[f]=v;e['null_reasons'][f]=None;e['evidence'][f]={'page':[1],'block_ids':['b1'],'quotes':['项目甲金额0元']}
    p={'scope_label':'目标公告','scope_reason':'本次披露项目中标','events':[e]}
    d={'pages':[{'page':1,'width':100,'height':100,'blocks':[{'page':1,'block_id':'b1','text':'项目甲金额0元','bbox':[1,1,50,20]}]}]}
    return p,d

class QualityTests(unittest.TestCase):
    def check(self,p=None,d=None,ok=True):
        a,b=fixture();return qm.inspect_payload(p or a,d or b,'bid',ok)
    def test_metric_empty_is_null(self):self.assertIsNone(qm.metric(0,0)['rate'])
    def test_metric_has_denominator(self):self.assertEqual(qm.metric(1,2),{'numerator':1,'denominator':2,'rate':.5})
    def test_zero_is_nonempty(self):
        d=self.check();self.assertEqual(d['evidence']['denominator'],2);self.assertTrue(d['structure_passed'])
    def test_false_is_nonempty(self):
        p,d=fixture();from pipeline.common import FIELDS
        e={f:None for f in FIELDS};e.update(record_id='E',null_reasons={f:'原文没有披露，需要复核' for f in FIELDS},evidence={});e['is_extension']=False;e['null_reasons']['is_extension']=None;e['evidence']['is_extension']=p['events'][0]['evidence']['amount'];p['events']=[e]
        a=qm.inspect_payload(p,d,'pledge');self.assertTrue(a['structure_passed']);self.assertEqual(a['evidence']['denominator'],1)
    def test_null_not_in_evidence_denominator(self):self.assertEqual(self.check()['null_fields'],16)
    def test_zero_events_not_hundred_percent(self):
        p,d=fixture();p['events']=[];a=self.check(p,d);self.assertIsNone(a['evidence']['rate']);self.assertTrue(a['zero_events'])
    def test_missing_field_fails(self):
        p,d=fixture();p['events'][0].pop('amount');self.assertFalse(self.check(p,d)['structure_passed'])
    def test_value_reason_conflict(self):
        p,d=fixture();p['events'][0]['null_reasons']['amount']='未披露';self.assertFalse(self.check(p,d)['structure_passed'])
    def test_vague_null_reason_fails(self):
        p,d=fixture();p['events'][0]['null_reasons']['tenderer']='未知';self.assertFalse(self.check(p,d)['structure_passed'])
    def test_empty_value_fails(self):
        p,d=fixture();p['events'][0]['project_name']='';self.assertFalse(self.check(p,d)['structure_passed'])
    def test_wrong_enum_fails(self):
        p,d=fixture();p['events'][0]['event_type']='不存在';self.assertFalse(self.check(p,d)['structure_passed'])
    def test_number_bool_ratio_nan_negative_rejected(self):
        for f,v in [('amount',False),('amount',-1),('amount',float('nan')),('consortium_share_ratio',50)]:
            with self.subTest(f=f,v=v):
                p,d=fixture();p['events'][0][f]=v;self.assertFalse(self.check(p,d)['structure_passed'])
    def test_bad_date_and_9999(self):
        for value,valid in [('2026-02-30',False),('2026/10/07',False),('9999-01-01',True)]:
            p,d=fixture();p['events'][0]['notification_date']=value;p['events'][0]['null_reasons']['notification_date']=None;self.assertEqual(self.check(p,d)['structure_passed'],valid)
    def test_missing_citation_fails(self):
        p,d=fixture();p['events'][0]['evidence'].pop('amount');self.assertEqual(self.check(p,d)['evidence']['numerator'],1)
    def test_bad_page_fails(self):
        p,d=fixture();p['events'][0]['evidence']['amount']['page']=[2];self.assertEqual(self.check(p,d)['evidence']['numerator'],1)
    def test_wrong_quote_fails(self):
        p,d=fixture();p['events'][0]['evidence']['amount']['quotes']=['虚构'];self.assertEqual(self.check(p,d)['evidence']['numerator'],1)
    def test_missing_block_and_unaligned_quotes_fail(self):
        for key,value in [('block_ids',['bad']),('quotes',['项目甲金额0元','多余']),('page',[True])]:
            p,d=fixture();p['events'][0]['evidence']['amount'][key]=value;self.assertEqual(self.check(p,d)['evidence']['numerator'],1)
    def test_invalid_geometry_fails(self):
        p,d=fixture();d['pages'][0]['blocks'][0]['bbox']=[0,0,101,20];self.assertEqual(self.check(p,d)['evidence']['numerator'],0)
    def test_source_hash_failure_not_pass(self):self.assertEqual(self.check(ok=False)['evidence']['numerator'],0)
    def test_duplicate_block_ids_fail(self):
        p,d=fixture();d['pages'][0]['blocks']*=2;self.assertEqual(self.check(p,d)['evidence']['numerator'],0)
    def test_duplicate_event_ids_fail(self):
        p,d=fixture();p['events']*=2;self.assertFalse(self.check(p,d)['structure_passed'])
    def test_block_page_disagrees_with_container(self):
        p,d=fixture();d['pages'].append({'page':2,'width':100,'height':100,'blocks':[]});d['pages'][0]['blocks'][0]['page']=2;p['events'][0]['evidence']['amount']['page']=[2];self.assertEqual(self.check(p,d)['evidence']['numerator'],0)
    def test_noninteger_source_page_not_passed(self):
        p,d=fixture();d['pages'][0]['page']=1.0;self.assertEqual(self.check(p,d)['evidence']['numerator'],0)
    def test_counters_do_not_mutate_payload(self):
        p,d=fixture();old=copy.deepcopy((p,d));self.check(p,d);self.assertEqual((p,d),old)
    def test_latest_excludes_simulation_and_repeat(self):
        rows=[{'announcement_id':'1','mode':m,'run_id':str(i),'started_at':f'2026-10-0{i}T00:00:00+00:00'} for i,m in enumerate(['rules','ocr_rules','ocr_llm'],1)]
        v,x,e=qm.select_latest(rows,{'1'});self.assertEqual(v['1']['run_id'],'2');self.assertEqual(x['mock'],1);self.assertEqual(x['older_runs'],1)
    def test_latest_running_does_not_fall_back_to_success(self):
        a={'announcement_id':'1','mode':'rules','run_id':'a','started_at':'2026-10-01T00:00:00Z','status':'completed'};b={**a,'run_id':'b','started_at':'2026-10-02T00:00:00Z','status':'running'}
        self.assertEqual(qm.select_latest([a,b],{'1'})[0]['1']['status'],'running')
    def test_invalid_time_records_exception(self):
        a={'announcement_id':'1','mode':'rules','started_at':'bad'};self.assertEqual(len(qm.select_latest([a],{'1'})[2]),1)
    def test_rule_default_validation_is_ignored(self):
        p,d=fixture();p['valid']=True;p['events'][0]['amount']=-1;self.assertFalse(self.check(p,d)['structure_passed'])
    def test_ledgers_read_only_unknown_not_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'l.sqlite'
            with closing(sqlite3.connect(f)) as db:
                db.execute('create table requests(model,state,actual_tokens,reserved_tokens)');db.execute('insert into requests values(?,?,?,?)',('m','uncertain',None,100));db.commit()
            before=sha(f);v=qm.ledger_summary(f,'generative');self.assertEqual(v['unknown_usage_requests'],1);self.assertEqual(v['uncertain_requests'],1);self.assertEqual(v['models'][0]['unsettled_reserved_tokens'],100);self.assertEqual(sha(f),before)
    def test_frozen_report_counts(self):
        v=qm.retrieval_report(ROOT);self.assertTrue(v['available']);self.assertEqual(v['scores']['fusion']['announcement_top5']['numerator'],12);self.assertEqual(v['scores']['keyword']['announcement_top5']['numerator'],11);self.assertIsNone(v['independent_accuracy'])
    def test_summary_does_not_request_model_or_use_gold(self):
        from pipeline.retrieval_transport import Client
        with patch.object(Client,'request',side_effect=AssertionError('No model')),patch('pipeline.quality_metrics.inspect_payload',wraps=qm.inspect_payload) as check:
            d=qm.summary();self.assertEqual(d['scope']['corpus_documents'],31);self.assertEqual(d['new_real_API_requests'],0);self.assertIsNone(d['independent_accuracy'])
    def test_filters_latest_first(self):
        all_=qm.summary();bid=qm.summary('bid','rules');self.assertTrue(all(x['doc_type']=='bid' and x['mode']=='rules' for x in bid['documents']));self.assertEqual(all_['retrieval'],bid['retrieval'])
    def test_invalid_filters_rejected(self):
        for t,m in [('test',''),('','ocr_llm'),('','../rules')]:
            with self.assertRaises(ValueError):qm.summary(t,m)
    def test_json_excel_exact_roundtrip(self):
        from openpyxl import load_workbook
        d=qm.summary('bid');wb=load_workbook(io.BytesIO(qm.export_xlsx(d)),read_only=True,data_only=False);text=''.join(r[1] for r in list(wb['完整JSON'].values)[1:]);self.assertEqual(json.loads(text),d);wb.close()
    def test_hash_cache_used_on_second_read(self):
        a=qm.summary();b=qm.summary();self.assertTrue(all(d['check_cache']=='hash_cache' for d in b['documents'] if d.get('checkable')));self.assertEqual(a['structure'],b['structure']);self.assertEqual(a['snapshot_id'],b['snapshot_id'])

if __name__=='__main__':unittest.main()
