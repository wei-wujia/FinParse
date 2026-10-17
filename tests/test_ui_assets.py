"""Exercise the real HTTP surface without model calls or modifying source data."""
import sys,threading,unittest,urllib.request,urllib.error
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.server_release import Handler
from http.server import ThreadingHTTPServer

from tests.authenticated_surface import admin_surface

@admin_surface
class UIAssetsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.base='http://127.0.0.1:'+str(cls.server.server_port)
    @classmethod
    def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.thread.join()
    def test_public_assets_correct_content_types(self):
        for path,content in [('/assets/styles.css','text/css'),('/assets/app.js','text/javascript')]:
            with urllib.request.urlopen(self.base+path) as r:
                self.assertEqual(content,r.headers.get_content_type());body=r.read()
                if path.endswith('styles.css'):
                    self.assertIn(b'@import',body)
                    for module in ('ui-base.css','ui-workbench.css','ui-brand.css'):
                        with urllib.request.urlopen(self.base+'/assets/'+module) as css:
                            self.assertEqual(css.headers.get_content_type(),'text/css')
                            self.assertGreater(len(css.read()),100)
                else:self.assertGreater(len(body),1000)
    def test_static_route_does_not_expose_server_or_ledger(self):
        for path in ['/assets/../server_release.py','/assets/%2e%2e/server_release.py','/assets/app.js/../server_release.py','/assets/../../runs/free_token_ledger.sqlite','/assets/app.js%00','/assets/styles.css.bak']:
            with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(self.base+path)
            self.assertEqual(403,error.exception.code)
    def test_legacy_acceptance_route_serves_same_workspace(self):
        with urllib.request.urlopen(self.base+'/') as a,urllib.request.urlopen(self.base+'/acceptance') as b:
            self.assertEqual(a.read(),b.read())
    def test_file_routes_still_block_ledger_and_traversal(self):
        for path in ['/files/runs/free_token_ledger.sqlite','/files/runs/../../app/server_release.py']:
            with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(self.base+path)
            self.assertEqual(403,error.exception.code)
    def test_retrieval_assets_and_private_database_boundary(self):
        for path,content in [('/assets/retrieval.css','text/css'),('/assets/retrieval.js','text/javascript')]:
            with urllib.request.urlopen(self.base+path) as response:self.assertEqual(response.headers.get_content_type(),content)
        for path in ['/files/retrieval/usage.sqlite','/assets/retrieval.js.bak','/assets/%2e%2e/retrieval/sources/1225570875.json']:
            with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(self.base+path)
            self.assertEqual(error.exception.code,403)
    def test_status_and_source_get_never_send_model_request(self):
        from unittest.mock import patch
        from pipeline.retrieval_transport import Client
        with patch.object(Client,'request',side_effect=AssertionError('GET must never call model')):
            with urllib.request.urlopen(self.base+'/api/retrieval/status?scope=training') as response:self.assertIn(b'train',response.read())
            with urllib.request.urlopen(self.base+'/api/retrieval/source?scope=training&id=1225570875') as response:self.assertIn(b'parsed',response.read())
    def test_quality_get_exports_and_private_routes(self):
        import json
        from unittest.mock import patch
        from pipeline.retrieval_transport import Client
        with patch.object(Client,'request',side_effect=AssertionError('GET must not call model')):
            with urllib.request.urlopen(self.base+'/api/quality/summary?scope=training&doc_type=bid') as r:
                d=json.load(r);self.assertIsNone(d['independent_accuracy']);self.assertEqual(d['new_real_API_requests'],0)
            with urllib.request.urlopen(self.base+'/api/quality/export?scope=training&doc_type=bid&format=xlsx') as r:self.assertEqual(r.read()[:2],b'PK')
            with urllib.request.urlopen(self.base+'/api/quality/export?scope=training&doc_type=bid&format=json') as r:self.assertIn('definitions',json.load(r))
        for path in ['/api/quality/summary?scope=training&mode=ocr_llm','/api/quality/export?scope=training&format=../../runs/free_token_ledger.sqlite']:
            with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(self.base+path)
            self.assertEqual(e.exception.code,400)
        for path in ['/assets/quality.js.bak','/files/quality/cache/x.json']:
            with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(self.base+path)
            self.assertEqual(e.exception.code,403)
    def test_quality_styles_and_script(self):
        for path,content in [('/assets/quality.js','text/javascript'),('/assets/quality.css','text/css')]:
            with urllib.request.urlopen(self.base+path) as r:self.assertEqual(r.headers.get_content_type(),content)

if __name__=='__main__':unittest.main()
