import copy,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
from pipeline.common import write,VERSION
from pipeline.quality_snapshot import view,exported

class QualitySnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.seed={'snapshot_id':'historical','generated_at':'2026-10-14T00:00:00+00:00','version':'1.6.28','filters':{'doc_type':'','mode':''},'independent_accuracy':None,'values':[1,2]}
        write(self.root/'reports/current-quality.json',self.seed)
    def poll(self,**kw):
        for _ in range(100):
            r=view(root=self.root,refresh=False,**kw)
            if r['verification']['state']!='checking':return r
            time.sleep(.01)
        self.fail('background check timed out')
    def test_old_snapshot_is_immediate_and_current_recheck_is_explicit(self):
        release=threading.Event();calls=[]
        def summary(**kwargs):
            calls.append(kwargs);release.wait(3)
            return {**self.seed,'snapshot_id':'current','version':VERSION}
        with patch('pipeline.quality_snapshot.quality_metrics.summary',side_effect=summary):
            started=time.monotonic();first=view(root=self.root)
            self.assertLess(time.monotonic()-started,.5)
            self.assertEqual('1.6.28',first['record']['snapshot_version']);self.assertFalse(first['verification']['is_current_recheck'])
            second=view(root=self.root);self.assertEqual('checking',second['verification']['state']);self.assertEqual(1,len(calls))
            release.set();last=self.poll()
        self.assertTrue(last['verification']['is_current_recheck']);self.assertEqual(self.seed,exported(first['record']['record_id'],root=self.root))
    def test_failure_keeps_labelled_previous_snapshot(self):
        with patch('pipeline.quality_snapshot.quality_metrics.summary',side_effect=RuntimeError('controlled failure')):
            view(root=self.root);last=self.poll()
        self.assertEqual('failed',last['verification']['state']);self.assertFalse(last['verification']['is_current_recheck']);self.assertEqual('1.6.28',last['record']['snapshot_version'])
    def test_filter_does_not_reuse_unfiltered_snapshot(self):
        r=view('bid',root=self.root,refresh=False);self.assertIsNone(r['record'])
    def test_export_pins_filters_and_content(self):
        first=view(root=self.root,refresh=False);rid=first['record']['record_id']
        with self.assertRaises(ValueError):exported(rid,'bid',root=self.root)
        write(self.root/'quality/snapshot-history'/(rid+'.json'),{**self.seed,'values':[99]})
        with self.assertRaises(ValueError):exported(rid,root=self.root)
        with self.assertRaises(ValueError):exported('../reports/current-quality',root=self.root)
