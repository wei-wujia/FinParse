import copy
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import httpx
from pipeline import common,task_origin
from app import presentation,server_release as server

from tests.authenticated_surface import admin_surface

@admin_surface
class OriginTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.job={'job_id':'fixture','mode':'rules','status':'completed','items':[{'announcement_id':'sample','status':'completed','run_id':'preserved'}]}
        common.write(self.root/'config/historical-test-jobs.json',{'jobs':[{'job_id':'fixture','record_fingerprint':common.fingerprint(self.job)}]})

    def test_confirmed_record_is_classified_without_mutating_it(self):
        original=copy.deepcopy(self.job);result=presentation.present_job(self.job,self.root)
        self.assertEqual('historical_test',result['task_classification']['kind'])
        self.assertEqual('历史测试任务，未生成抽取结果',result['task_classification']['label'])
        self.assertEqual(original,self.job);self.assertFalse(result['items'][0]['artifacts']['result'])

    def test_missing_file_and_placeholder_alone_are_not_test_proof(self):
        job=copy.deepcopy(self.job);job['job_id']='ordinary'
        self.assertEqual({'kind':'formal'},task_origin.classify(job,self.root))

    def test_changed_original_record_is_visible_with_warning(self):
        job=copy.deepcopy(self.job);job['status']='failed'
        result=task_origin.classify(job,self.root)
        self.assertEqual('formal',result['kind']);self.assertIn('未自动隐藏',result['warning'])

    def test_no_registry_does_not_hide_tasks(self):
        with tempfile.TemporaryDirectory() as other:self.assertEqual({'kind':'formal'},task_origin.classify(self.job,Path(other)))

    def test_http_status_returns_read_only_classification(self):
        http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler);thread=threading.Thread(target=http.serve_forever,daemon=True)
        with patch.object(common,'ROOT',self.root),patch.object(presentation,'ROOT',self.root),patch.object(server.jobs,'list_jobs',return_value=[self.job]),\
             patch.object(server,'live_status',return_value={}),patch('pipeline.release_status.issues',return_value={}):
            thread.start()
            try:
                with httpx.Client(base_url='http://127.0.0.1:'+str(http.server_port),trust_env=False) as client:
                    response=client.get('/api/status');self.assertEqual(200,response.status_code)
                    self.assertEqual('historical_test',response.json()['jobs'][0]['task_classification']['kind'])
                    self.assertFalse((self.root/'runs').exists());self.assertFalse((self.root/'jobs').exists())
            finally:http.shutdown();http.server_close();thread.join()

    def test_invalid_registry_does_not_hide_or_block_tasks(self):
        (self.root/'config/historical-test-jobs.json').write_text('broken',encoding='utf-8')
        result=task_origin.classify(self.job,self.root)
        self.assertEqual('formal',result['kind']);self.assertIn('无法读取',result['warning'])

if __name__=='__main__':unittest.main()
