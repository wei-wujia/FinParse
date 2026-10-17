"""Batch ownership preserves scope; snapshot reads never wait for full rechecks."""
import threading,time,unittest
from unittest.mock import patch
from pipeline import access_control as ac,upload_quality as q
from pipeline.common import read,write
from tests.access_sandbox import Sandbox

class UploadQualitySpeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.box=Sandbox();cls.s=cls.box.__enter__()
    @classmethod
    def tearDownClass(cls):cls.box.__exit__(None,None,None)
    def wait_ready(self,kind=''):
        for _ in range(200):
            reply=self.s.a.get('/api/quality/snapshot',params={'background':'1','refresh':'0','doc_type':kind}).json()
            if reply['verification']['state']!='checking':return reply
            time.sleep(.02)
        self.fail('Background check did not finish')
    def test_01_batch_scope_matches_single_scope_without_per_run_database_reads(self):
        snapshot=ac.ownership_snapshot(self.s.root)
        rows=[read(p) for p in (self.s.root/'runs').glob('*/run.json')]
        expected={r['run_id']:ac.run_scope(r,self.s.root) for r in rows}
        with patch.object(ac,'connect',side_effect=AssertionError('No per-run database access')):
            self.assertEqual(expected,{r['run_id']:ac.run_scope(r,self.s.root,ownership=snapshot) for r in rows})
            found=q.runs(self.s.root,snapshot)
        self.assertNotIn(self.s.training,{r['announcement_id'] for r in found})
        with self.assertRaises(ValueError):ac.run_scope(rows[0],self.s.root/'other',ownership=snapshot)
        upload=next(r for r in rows if r['announcement_id']==self.s.ids[0])
        with ac.connect(self.s.root) as db:db.execute('INSERT OR REPLACE INTO runs VALUES (?,?,?)',(upload['run_id'],None,'training'))
        try:
            fresh=ac.ownership_snapshot(self.s.root)
            self.assertEqual('training',ac.run_scope(upload,self.s.root,ownership=fresh))
        finally:
            with ac.connect(self.s.root) as db:db.execute('DELETE FROM runs WHERE id=?',(upload['run_id'],))
    def test_02_nonblocking_saved_snapshot_background_failure_update_and_pinned_export(self):
        saved=q.view(root=self.s.root)['record'];release=threading.Event();entered=threading.Event();original=q._refresh
        self.s.seed_run(self.s.ids[0],'failed',False,rid='new-speed-failure',time='2026-10-17T01:00:00+00:00')
        def delayed(*args):entered.set();release.wait(10);original(*args)
        try:
            with patch.object(q,'_refresh',side_effect=delayed) as worker:
                start=time.monotonic();r=self.s.a.get('/api/quality/snapshot?background=1');elapsed=time.monotonic()-start
                self.assertEqual(200,r.status_code,r.text);self.assertLess(elapsed,1)
                value=r.json();self.assertEqual(saved['record_id'],value['record']['record_id']);self.assertEqual('checking',value['verification']['state']);self.assertTrue(entered.wait(1))
                for _ in range(3):
                    poll=self.s.a.get('/api/quality/snapshot?background=1').json();self.assertEqual('checking',poll['verification']['state'])
                self.assertEqual(1,worker.call_count)
                exported=self.s.a.get('/api/quality/export',params={'snapshot_record':saved['record_id']}).json();self.assertEqual(saved['data'],exported)
                release.set();latest=self.wait_ready();self.assertEqual('ready',latest['verification']['state'])
                doc=next(d for d in latest['record']['data']['documents'] if d['announcement_id']==self.s.ids[0]);self.assertEqual('new-speed-failure',doc['run_id']);self.assertEqual('failed',doc['status'])
                self.assertEqual(saved['data'],self.s.a.get('/api/quality/export',params={'snapshot_record':saved['record_id']}).json())
        finally:
            release.set()
            path=self.s.root/'runs/new-speed-failure';self.assertEqual(path.parent,self.s.root/'runs');__import__('shutil').rmtree(path)
    def test_03_unchanged_inputs_skip_repeated_checks(self):
        first=q.view(root=self.s.root)['record']
        with patch.object(q,'summary',side_effect=AssertionError('Unchanged inputs must reuse snapshot')):
            second=q.view(root=self.s.root)['record']
        self.assertEqual(first['record_id'],second['record_id'])
    def test_04_new_filter_never_reuses_other_filter_snapshot(self):
        reply=self.s.a.get('/api/quality/snapshot?background=1&doc_type=bid').json()
        if reply['record'] is not None:self.assertEqual('bid',reply['record']['data']['filters']['doc_type'])
        ready=self.wait_ready('bid');self.assertEqual('bid',ready['record']['data']['filters']['doc_type']);self.assertEqual([],ready['record']['data']['documents'])
        self.assertEqual(403,self.s.a.get('/api/quality/snapshot?background=1&scope=training').status_code)
    def test_05_tampered_snapshot_is_not_served(self):
        record=q.view(root=self.s.root)['record'];path=self.s.root/'quality/uploads/snapshots'/(record['record_id']+'.json')
        bad=read(path);bad['data']['processing']['status_counts']['completed']=999;write(path,bad)
        result=self.s.a.get('/api/quality/snapshot?background=1').json()
        self.assertIsNone(result['record'])
        ready=self.wait_ready();self.assertEqual('ready',ready['verification']['state']);self.assertNotEqual(999,ready['record']['data']['processing']['status_counts'].get('completed'))

if __name__=='__main__':unittest.main()
