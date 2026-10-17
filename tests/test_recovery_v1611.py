import copy,json,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from pipeline.common import ROOT,read,write
from pipeline import jobs
from pipeline.model_pool_v1425 import CapabilityRouter
from pipeline.provider import ModelApiError
from pipeline.live_atomic_v1425 import config
from pipeline.release_status_v1611 import latest,report_group

class Recovery1611(unittest.TestCase):
    def router(self,handler):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        pool=copy.deepcopy(read(ROOT/'config/免费模型顺序_v1425.json'));pool['models']=[m for m in pool['models'] if m.get('free_stop_enabled') and m.get('expiry')][-2:]
        for e in pool['models']:e.update(expiry='2099-01-01',stream=False)
        return CapabilityRouter(pool,config(),root=Path(t.name),environ={'DASHSCOPE_API_KEY':'OFFLINE_ONLY'},transport=httpx.MockTransport(handler),max_calls=3)
    def invoke(self,r):return r.call([{'role':'user','content':'JSON'}],{'type':'json_schema','json_schema':{'name':'x','schema':{'type':'object','properties':{},'additionalProperties':False},'strict':True}})
    def test_read_timeout_is_not_resent(self):
        calls=[]
        def send(req):calls.append(req);raise httpx.ReadTimeout('after send')
        r=self.router(send)
        with self.assertRaises(ModelApiError) as e:self.invoke(r)
        self.assertEqual(1,len(calls));self.assertFalse(e.exception.retryable)
        self.assertEqual('server_receipt_unknown',e.exception.send_state)
    def test_connection_timeout_is_bounded_retry(self):
        calls=[]
        def send(req):calls.append(req);raise httpx.ConnectTimeout('before send')
        r=self.router(send)
        with patch('pipeline.model_pool_v1425.time.sleep'):
            with self.assertRaises(ModelApiError):self.invoke(r)
        self.assertEqual(3,len(calls));self.assertEqual(1,len({json.loads(q.content)['model'] for q in calls}))
    def test_decoding_error_not_retried(self):
        calls=[]
        def send(req):calls.append(req);raise httpx.DecodingError('broken body')
        with self.assertRaises(ModelApiError):self.invoke(self.router(send))
        self.assertEqual(1,len(calls))
    def test_http429_bounded_retry(self):
        calls=[]
        def send(req):calls.append(req);return httpx.Response(429,json={'error':{'code':'RateLimit'}})
        with patch('pipeline.model_pool_v1425.time.sleep'):
            with self.assertRaises(ModelApiError):self.invoke(self.router(send))
        self.assertEqual(3,len(calls))
    def test_http400_not_retried(self):
        calls=[]
        def send(req):calls.append(req);return httpx.Response(400,json={'error':{'code':'BadArgument'}})
        with self.assertRaises(ModelApiError):self.invoke(self.router(send))
        self.assertEqual(1,len(calls))
    def temp_root(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);return Path(t.name)
    def record(self,root,aid='a',status='completed',mode='ocr_rules',rid='finished'):
        folder=root/'runs'/rid
        write(folder/'run.json',{'run_id':rid,'announcement_id':aid,'mode':mode,'status':status,'event_count':2,'new_api_calls':0})
        for n in ('result.json','export.json'):write(folder/n,{})
        (folder/'result.xlsx').write_bytes(b'fixture')
        return {'announcement_id':aid,'status':'running','run_id':rid}
    def test_commit_gap_adopts_finished_run(self):
        root=self.temp_root();item=self.record(root)
        with patch('pipeline.jobs.ROOT',root):self.assertTrue(jobs.adopt_finished(item,'ocr_rules'))
        self.assertEqual('completed',item['status']);self.assertEqual('finished',item['run_id'])
    def test_missing_export_not_adopted(self):
        root=self.temp_root();item=self.record(root);(root/'runs/finished/result.xlsx').unlink()
        with patch('pipeline.jobs.ROOT',root):self.assertFalse(jobs.adopt_finished(item,'ocr_rules'))
    def test_foreign_run_is_rejected(self):
        root=self.temp_root();item=self.record(root);item['announcement_id']='other'
        with patch('pipeline.jobs.ROOT',root):
            with self.assertRaises(ValueError):jobs.adopt_finished(item,'ocr_rules')
    def test_unknown_live_run_protected(self):
        root=self.temp_root();item=self.record(root,status='running',mode='ocr_llm_live')
        with patch('pipeline.jobs.ROOT',root):self.assertTrue(jobs.unknown_send(item))
    def test_running_local_job_can_resume(self):
        root=self.temp_root();item=self.record(root,status='running')
        with patch('pipeline.jobs.ROOT',root):self.assertFalse(jobs.unknown_send(item))
    def test_business_failure_does_not_stop_next_document(self):
        root=self.temp_root();jid='a'*32
        write(root/'jobs'/jid/'job.json',{'job_id':jid,'created_at':'2026-10-12','mode':'ocr_llm_live','status':'running','items':[{'announcement_id':a,'doc_type':'bid','status':'queued'} for a in ('a','b')]})
        calls=[]
        def run(a,mode,**kw):
            calls.append(a);kw['on_started']({'run_id':a,'started_at':'now'})
            return {'run_id':a,'status':'quality_failed' if a=='a' else 'completed'}
        with patch('pipeline.jobs.ROOT',root),patch('pipeline.jobs.run',side_effect=run):jobs.work(jid)
        self.assertEqual(['a','b'],calls)
    def test_transport_failure_stops_real_batch(self):
        root=self.temp_root();jid='b'*32
        write(root/'jobs'/jid/'job.json',{'job_id':jid,'created_at':'2026-10-12','mode':'ocr_llm_live','status':'running','items':[{'announcement_id':a,'doc_type':'bid','status':'queued'} for a in ('a','b')]})
        calls=[]
        def run(a,mode,**kw):calls.append(a);return {'run_id':a,'status':'failed'}
        with patch('pipeline.jobs.ROOT',root),patch('pipeline.jobs.run',side_effect=run):jobs.work(jid)
        self.assertEqual(['a'],calls);self.assertEqual('blocked',read(root/'jobs'/jid/'job.json')['items'][1]['status'])
    def test_different_modes_kept_separately(self):
        rows=[{'announcement_id':'a','run_id':'model','started_at':'2026-10-11T00:00:00+00:00','mode':'ocr_llm_live'},{'announcement_id':'a','run_id':'rule','started_at':'2026-10-12T00:00:00+00:00','mode':'ocr_rules'}]
        self.assertEqual('model',latest(rows,'ocr_llm_live')['a']['run_id']);self.assertEqual('rule',latest(rows)['a']['run_id'])
    def test_acceptance_fixture_excluded(self):
        self.assertFalse(latest([{'announcement_id':'a','mode':'ocr_rules','acceptance_fixture':True}]))
    def test_counts_come_from_rows_not_description(self):
        root=self.temp_root();write(root/'x.json',{'runs':[{'event_count':1,'status':'completed'},{'event_count':2,'status':'completed'}],'notice':'wrong total 11'})
        self.assertEqual(3,report_group(root,'x.json')['events'])
    def test_finished_partial_result_not_automatically_reprocessed(self):
        root=self.temp_root();jid='c'*32
        write(root/'jobs'/jid/'job.json',{'job_id':jid,'created_at':'2026-10-12','mode':'rules','status':'running','items':[{'announcement_id':'a','doc_type':'bid','status':'partial_failure','run_id':'old'}]})
        with patch('pipeline.jobs.ROOT',root),patch('pipeline.jobs.run',side_effect=AssertionError('Do not rerun a terminal item')):jobs.work(jid)
        self.assertEqual('old',read(root/'jobs'/jid/'job.json')['items'][0]['run_id'])
    def test_recovery_does_not_interrupt_another_active_worker(self):
        from pipeline.release_io import exclusive
        root=self.temp_root();jid='d'*32
        write(root/'jobs'/jid/'job.json',{'job_id':jid,'created_at':'2026-10-12','mode':'rules','status':'running','items':[]})
        with patch('pipeline.jobs.ROOT',root),exclusive(root/'jobs/worker-lease'):
            result=jobs.recover()
        self.assertTrue(result['recovery_skipped']);self.assertEqual('running',read(root/'jobs'/jid/'job.json')['status'])

if __name__=='__main__':unittest.main()
