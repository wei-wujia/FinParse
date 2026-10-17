import json,tempfile,threading,unittest,urllib.request
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from pipeline.common import write,read
from pipeline.state_projection import current,issues
from app.server_release import Handler


from tests.authenticated_surface import admin_surface

@admin_surface
class ProjectionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  self.original={'version':'old','items':[{'id':'old','title':'旧状态','status':'旧85事件','reason':'历史解释'}]}
  write(self.root/'剩余问题清单.json',self.original)
  write(self.root/'config/retrieval-corpus.json',{'documents':[]})
  rows=[{'announcement_id':'A','run_id':'new','status':'quality_failed','mode':'rules','started_at':'2026-10-13T00:00:00Z','event_count':1}]
  write(self.root/'runs/new/run.json',rows[0])
  write(self.root/'runs/new/failure-triage.json',{'issues':[{'reason':'保留待核','source_ids':['p1_line_1'],'pages':[1]}]})
  write(self.root/'reports/stress-convergence-v1616.json',{'version':'1.6.16','time':'2026-10-13','documents':rows})
  write(self.root/'reports/complex-training-live-v1612.json',{'version':'1.6.12','time':'2026-10-12','runs':[dict(rows[0],status='completed',event_count=5)]})
  self.before={p.relative_to(self.root).as_posix():p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
 def tearDown(self):
  self.assertEqual(self.before,{p.relative_to(self.root).as_posix():p.read_bytes() for p in self.root.rglob('*') if p.is_file()});self.tmp.cleanup()
 def test_projection_deterministic_and_scopes_separate(self):
  a=current(self.root);b=current(self.root);self.assertEqual(a,b)
  self.assertEqual(a['groups']['stress_current']['status_counts'],{'quality_failed':1})
  self.assertEqual(a['groups']['complex_new_original']['status_counts'],{'completed':1})
  self.assertNotEqual(a['groups']['stress_current']['stage'],a['groups']['complex_new_original']['stage'])
 def test_pending_locations_reuse_current_run(self):
  row=current(self.root)['pending_stress'][0]
  self.assertEqual(row['run_id'],'new');self.assertEqual(row['issues'][0]['source_ids'],['p1_line_1'])
 def test_historical_record_preserved_and_labelled(self):
  out=issues(self.root)
  self.assertEqual(out['items'][0]['historical_record'],self.original['items'][0])
  self.assertIn('历史',out['items'][0]['status'])
  self.assertEqual(out['current_projection']['projection_id'],out['current_summary']['current_projection']['projection_id'])
 def test_http_and_export_same_projection_no_processing(self):
  with patch('app.server_release.ROOT',self.root),patch('app.server_release.jobs.start',side_effect=AssertionError('GET cannot process')),patch('pipeline.model_pool_v1425.CapabilityClient.request',side_effect=AssertionError('GET cannot infer')):
   server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
   try:
    base='http://127.0.0.1:'+str(server.server_port)
    with urllib.request.urlopen(base+'/api/project/current') as f:a=json.load(f)
    with urllib.request.urlopen(base+'/api/project/export') as f:b=json.load(f)
    self.assertEqual(a,b);self.assertEqual(a,current(self.root))
   finally:server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()
