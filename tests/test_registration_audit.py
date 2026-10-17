"""Deletion, upload labels and append-only receipts on disposable registries."""
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from unittest.mock import patch
import httpx
from pipeline import common, catalog as registry, operation_audit as audit
from app import server_release as server
from tests import test_upload_classification as fixtures


from tests.authenticated_surface import admin_surface

@admin_surface
class RegistrationAuditTests(unittest.TestCase):
    setUp=fixtures.UploadTests.setUp
    upload=fixtures.UploadTests.upload

    def test_pdf_title_is_not_original_filename(self):
        row=self.upload()
        self.assertEqual('关于中标重大项目的公告',row['title'])
        self.assertTrue(row['original_filename'].endswith('.pdf'))
        self.assertEqual('native_pdf_title',row['title_source'])

    def test_missing_title_is_explicit(self):
        self.detect.return_value.update(evidence='')
        self.assertEqual('公告标题待识别',self.upload()['title'])

    def test_backfill_reuses_evidence_without_writing_manifest(self):
        row=self.upload();manifest=self.root/'data/uploads_manifest.json';before=manifest.read_bytes()
        with patch('pipeline.document_classifier.native_title',side_effect=AssertionError('must reuse evidence')):
            report=registry.backfill_titles()
        self.assertEqual(before,manifest.read_bytes());self.assertEqual(row['title'],report[0]['title'])

    def test_delete_preserves_bytes_and_restore_deduplicates(self):
        row=self.upload();aid=row['announcement_id'];manifest=self.root/'data/uploads_manifest.json'
        before=manifest.read_bytes();source=self.root/'data/pdfs'/row['filename']
        result=registry.delete_document(aid)
        self.assertTrue(result['source_preserved']);self.assertEqual([],registry.catalog())
        self.assertEqual(before,manifest.read_bytes());self.assertEqual(self.data,source.read_bytes())
        with self.assertRaisesRegex(ValueError,'删除'):common.load_document(aid)
        self.assertEqual(aid,common.load_document(aid,include_deleted=True)[0]['announcement_id'])
        restored=self.upload();self.assertTrue(restored['restored']);self.assertTrue(restored['deduplicated'])
        self.assertEqual(aid,restored['announcement_id']);self.assertEqual(1,len(registry.catalog()))
        self.assertEqual(before,manifest.read_bytes())

    def test_fixed_and_unknown_ids_cannot_be_deleted(self):
        common.write(self.root/'data/manifest.json',[{'announcement_id':'fixed','split':'train','sha256':'fixed','filename':'x.pdf'}])
        with self.assertRaises(PermissionError):registry.delete_document('fixed')
        with self.assertRaises(PermissionError):registry.delete_document('../data')

    def test_active_job_blocks_delete(self):
        row=self.upload();aid=row['announcement_id']
        common.write(self.root/'jobs/test/job.json',{'status':'queued','items':[{'announcement_id':aid}]})
        with self.assertRaisesRegex(RuntimeError,'排队'):registry.delete_document(aid)
        self.assertEqual(1,len(registry.catalog()))

    def test_active_run_blocks_delete(self):
        row=self.upload();aid=row['announcement_id']
        common.write(self.root/'runs/test/run.json',{'announcement_id':aid,'status':'running'})
        with self.assertRaises(RuntimeError):registry.delete_document(aid)

    def test_deleted_registration_cannot_be_corrected(self):
        row=self.upload();registry.delete_document(row['announcement_id'])
        with self.assertRaisesRegex(ValueError,'删除'):registry.set_document_type(row['announcement_id'],'pledge',1)

    def test_hash_chain_rejects_tampering(self):
        with audit.operation('upload',{'filename':'x.pdf'}):pass
        with audit.connect() as c:c.execute("UPDATE events SET body='{}' WHERE seq=1")
        with self.assertRaisesRegex(RuntimeError,'完整性'):audit.listing()
        with self.assertRaises(RuntimeError):
            with audit.operation('delete',{'id':'x'}):self.fail('must stop before action')

    def test_concurrent_receipts_and_pending(self):
        def record(i):
            with audit.operation('upload',{'filename':str(i)+'.pdf'}):pass
        with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(record,range(13)))
        data=audit.listing({'page':'2'});self.assertEqual(13,data['total']);self.assertEqual(26,data['receipts']);self.assertEqual(3,len(data['rows']))
        audit.append({'operation_id':'interrupted','action':'delete','outcome':'started','subject':{},'time':common.now()})
        self.assertEqual('started',audit.listing({'outcome':'started'})['rows'][0]['outcome'])

    def test_http_upload_delete_restore_failures_are_audited(self):
        http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler);thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
        try:
            with httpx.Client(base_url='http://127.0.0.1:'+str(http.server_port)) as client,patch.object(server.jobs,'start',side_effect=AssertionError('no processing')):
                payload={'filename':'filename.pdf','base64':self.encoded}
                row=client.post('/api/upload',json=payload).json()
                self.assertEqual('关于中标重大项目的公告',row['title'])
                aid=row['announcement_id']
                self.assertEqual(200,client.post('/api/document-delete',json={'id':aid}).status_code)
                self.assertEqual([],registry.catalog())
                self.assertTrue(client.post('/api/upload',json=payload).json()['restored'])
                self.assertEqual(400,client.post('/api/upload',json={'filename':'x.txt','base64':self.encoded}).status_code)
                self.assertEqual(403,client.post('/api/document-delete',json={'id':'fixed'}).status_code)
                self.assertEqual(403,client.post('/api/document-delete',json={'id':aid},headers={'Origin':'https://example.invalid'}).status_code)
                data=client.get('/api/audit').json();self.assertEqual(6,data['total']);self.assertEqual('verified',data['integrity'])
                self.assertNotIn(self.encoded,json.dumps(data));self.assertEqual(1,client.get('/api/audit?action=delete&outcome=success').json()['total'])
                self.assertEqual(3,client.get('/api/audit/export?action=upload').json()['total'])
        finally:http.shutdown();http.server_close();thread.join()


if __name__=='__main__':unittest.main()
