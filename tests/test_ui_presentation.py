import json,tempfile,threading,unittest,urllib.request
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from app.server_release import Handler
from app.presentation import artifacts

from tests.authenticated_surface import admin_surface

@admin_surface
class PresentationHTTPTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  self.runs=[{'run_id':name,'announcement_id':name,'started_at':'2026-10-12T00:00:00Z','status':'completed','mode':'rules'} for name in ['full','parsed','missing']]
  for r in self.runs:
   folder=self.root/'runs'/r['run_id'];folder.mkdir(parents=True);(folder/'run.json').write_text(json.dumps(r))
  for name in ['parsed.json','result.json','export.json','result.xlsx']:(self.root/'runs/full'/name).write_bytes(b'original')
  (self.root/'runs/parsed/parsed.json').write_text('{}')
  self.job={'job_id':'fixture','status':'completed','items':[dict(r) for r in self.runs]+[{'announcement_id':'unknown'},{'run_id':'../outside','announcement_id':'invalid'},{'run_id':'.. ','announcement_id':'windows-alias'}]}
  self.before={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
  self.patches=[patch('app.server_release.ROOT',self.root),patch('app.presentation.ROOT',self.root),patch('app.server_release.jobs.list_jobs',return_value=[self.job]),patch('app.server_release.live_status',return_value={}),patch('pipeline.release_status.issues',return_value={}),patch('pipeline.retrieval_transport.Client.request',side_effect=AssertionError('GET cannot call model')),patch('app.server_release.jobs.start',side_effect=AssertionError('GET cannot start job'))]
  for p in self.patches:p.start()
  self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.base='http://127.0.0.1:'+str(self.server.server_port)
 def tearDown(self):
  self.server.shutdown();self.server.server_close();self.thread.join()
  for p in reversed(self.patches):p.stop()
  self.assertEqual(self.before,{str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()});self.tmp.cleanup()
 def get(self,path):
  with urllib.request.urlopen(self.base+path) as r:return json.load(r)
 def test_runs_file_flags_and_record_status_unchanged(self):
  rows={r['run_id']:r for r in self.get('/api/runs')}
  self.assertEqual(rows['full']['artifacts'],dict(parsed=True,result=True,export_json=True,excel=True))
  self.assertEqual(rows['parsed']['artifacts'],dict(parsed=True,result=False,export_json=False,excel=False))
  self.assertFalse(any(rows['missing']['artifacts'].values()))
  self.assertTrue(all(r['status']=='completed' for r in rows.values()))
 def test_job_items_expose_same_flags_unknown_and_invalid(self):
  items=self.get('/api/status')['jobs'][0]['items']
  self.assertEqual(items[0]['artifacts'],next(r for r in self.get('/api/runs') if r['run_id']=='full')['artifacts'])
  self.assertIsNone(items[-1]['artifacts']);self.assertIsNone(items[-2]['artifacts'])
  self.assertEqual(self.job['items'][0].get('artifacts'),None)
 def test_unsafe_ids_never_probe_outside_run_directory(self):
  for rid in [None,4,'','..','../outside','x/y','x\\y','C:outside','. ','.. ','full.','full ','x\x00','x*']:
   self.assertIsNone(artifacts(rid,self.root))

if __name__=='__main__':unittest.main()
