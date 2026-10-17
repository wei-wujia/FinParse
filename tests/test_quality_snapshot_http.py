import json,threading,tempfile,time,unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
import httpx
from pipeline.common import ROOT,read,write,VERSION
from app import server_release as server

from tests.authenticated_surface import admin_surface

@admin_surface
class QualitySnapshotHTTPTests(unittest.TestCase):
    def test_get_is_nonblocking_and_export_matches_displayed_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);seed=read(ROOT/'reports/history/v1628-checks/current-quality.json')
            write(root/'reports/current-quality.json',seed);release=threading.Event()
            current={**seed,'version':VERSION,'snapshot_id':'current-test'}
            def calculate(**kwargs):release.wait(4);return current
            with patch.object(server,'ROOT',root),patch('pipeline.quality_snapshot.quality_metrics.summary',side_effect=calculate),\
                patch('pipeline.free_model_pool.FreeModelClient.request',side_effect=AssertionError('GET must never send')),\
                patch('pipeline.parser.parse',side_effect=AssertionError('GET must never parse')):
                http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler);thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
                try:
                    with httpx.Client(base_url='http://127.0.0.1:'+str(http.server_address[1]),timeout=5) as client:
                        start=time.monotonic();r=client.get('/api/quality/snapshot?scope=training');elapsed=time.monotonic()-start
                        self.assertEqual(200,r.status_code);self.assertLess(elapsed,1)
                        first=r.json();self.assertEqual('checking',first['verification']['state']);rid=first['record']['record_id']
                        export=client.get('/api/quality/export?scope=training',params={'scope':'training','snapshot_record':rid,'format':'json'})
                        self.assertEqual(first['record']['data'],export.json())
                        xlsx=client.get('/api/quality/export?scope=training',params={'scope':'training','snapshot_record':rid,'format':'xlsx'})
                        self.assertEqual(200,xlsx.status_code);self.assertTrue(xlsx.content.startswith(b'PK'))
                        bad=client.get('/api/quality/export?scope=training',params={'scope':'training','snapshot_record':rid,'doc_type':'bid'})
                        self.assertGreaterEqual(bad.status_code,400)
                        invalid=client.get('/api/quality/export?scope=training',params={'scope':'training','snapshot_record':'../../outside'})
                        self.assertGreaterEqual(invalid.status_code,400)
                        release.set()
                        for _ in range(100):
                            last=client.get('/api/quality/snapshot?scope=training&refresh=0').json()
                            if last['verification']['state']=='ready':break
                            time.sleep(.01)
                        self.assertTrue(last['verification']['is_current_recheck'])
                        self.assertEqual(seed,client.get('/api/quality/export?scope=training',params={'scope':'training','snapshot_record':rid}).json())
                finally:release.set();http.shutdown();http.server_close();thread.join()
