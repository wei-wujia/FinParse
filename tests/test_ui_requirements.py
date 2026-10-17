"""HTTP checks for document-directed UI changes; no processing requests."""
import unittest,threading,urllib.request,json
from http.server import ThreadingHTTPServer
from app.server_release import Handler
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
from tests.authenticated_surface import admin_surface

@admin_surface
class RequirementsUITests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start();cls.base='http://127.0.0.1:'+str(cls.server.server_port)
 @classmethod
 def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.thread.join()
 def test_new_stylesheet_declared_and_served(self):
  with urllib.request.urlopen(self.base+'/assets/ui-v1617.css') as r:
   self.assertEqual(r.headers.get_content_type(),'text/css');self.assertIn(b'.type-bid',r.read())
  d=json.loads((ROOT/'config/runtime-dependencies.json').read_text(encoding='utf-8'))
  for key in ('source_files','frontend_assets'):self.assertIn('app/assets/ui-v1617.css',d[key])
 def test_requested_template_changes_and_accessible_help(self):
  with urllib.request.urlopen(self.base+'/') as r:s=r.read().decode('utf-8')
  self.assertNotIn('class="eyebrow"',s);self.assertNotIn('class="nav-caption"',s);self.assertNotIn('失败 / 待续跑',s)
  self.assertIn('处理未完成',s);self.assertNotIn('class="inline-help candidate-help"',s)
  self.assertNotIn('由模型抽取或程序修复生成，供审阅核对',s)
 def test_form_handlers_remain_explicit(self):
  with urllib.request.urlopen(self.base+'/assets/retrieval.js') as r:s=r.read().decode('utf-8')
  self.assertIn('build.onclick = async',s);self.assertIn('form.onsubmit = async',s);self.assertIn('f.exact_text = exact.value',s)
  self.assertNotIn('索引是什么？',s);self.assertNotIn('index-help',s);self.assertNotIn('公告ID（精确）',s)
if __name__=='__main__':unittest.main()
