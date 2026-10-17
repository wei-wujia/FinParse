"""Upload classification and correction on disposable registries, never production jobs."""
import base64
import hashlib
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import httpx
from pipeline import catalog as registry, common, jobs, document_classifier as classifier
from app import server_release as server


from tests.authenticated_surface import admin_surface

@admin_surface
class TitleTests(unittest.TestCase):
    def test_supported_title_variants(self):
        for text,kind in [
            ('关于控股股东部分股份质押及解除质押的公告','pledge'),
            ('关于股份补充质押及展期的公告','pledge'),
            ('关于收到成交通知书的公告','bid'),
            ('关于子公司中标重大项目的公告','bid'),
            ('关于预中选项目的提示性公告','bid'),
            ('关于增持公司股份\n暨权益变动触及1%的公告','equity'),
            ('关于以集中竞价方式回购公司股份的进展公告','equity'),
            ('关于股东协议转让股份的公告','equity'),
            ('关於副总经理股份减持计划实施完毕的公告','equity'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(kind,classifier.classify_text(text)['doc_type'])

    def test_unrelated_body_cannot_override_title(self):
        r=classifier.classify_text('关于公司业绩预告的公告\n本公司及董事会保证信息真实\n历史中标合同及股份质押')
        self.assertEqual('unsupported',r['status']);self.assertIsNone(r['doc_type'])

    def test_multiple_types_and_no_text_are_not_guessed(self):
        for text in ('关于股份质押及减持计划的公告','', '关于其他事项的公告'):
            self.assertEqual('needs_review',classifier.classify_text(text)['status'])

    def test_ocr_fallback_cache_and_confidence(self):
        import pypdfium2 as pdfium
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'pipeline').mkdir();(root/'pipeline/ocr_worker.py').write_text('fixture')
            pdf=pdfium.PdfDocument.new();page=pdf.new_page(600,800);page.close();path=root/'blank.pdf';pdf.save(path);pdf.close()
            data=path.read_bytes()
            response={'lines':[{'text':'关于中标重大项目的公告','confidence':.99,'bbox':[1,10,300,40]}]}
            with patch.object(classifier,'ROOT',root),patch('pipeline.parser_regions.model_signature',return_value='fixture'),\
                 patch('pipeline.parser_regions.recognize_image',return_value=response) as recognize:
                first=classifier.classify_pdf(data);second=classifier.classify_pdf(data)
                self.assertEqual('bid',first['doc_type']);self.assertEqual('local_title_ocr',first['method'])
                self.assertEqual(first,second);self.assertEqual(1,recognize.call_count)
                self.assertTrue((root/first['ocr_record']).is_file())
                cached=list((root/'cache/upload-classification').glob('*/title-ocr.json'))[0]
                response['lines'][0]['confidence']=.4;common.write(cached,response)
                self.assertEqual('needs_review',classifier.classify_pdf(data)['status'])
                common.write(cached,{'lines':[]})
                self.assertEqual('unsupported',classifier.classify_pdf(data)['status'])

    def test_ocr_failure_keeps_explicit_manual_review(self):
        with patch.object(classifier,'native_title',return_value=classifier.classify_text('')),\
             patch('pipeline.parser_regions.model_signature',side_effect=RuntimeError('worker unavailable')):
            r=classifier.classify_pdf(b'fixture');self.assertEqual('needs_review',r['status'])
            self.assertEqual('failed',r['ocr_status']);self.assertIsNone(r['doc_type'])


@admin_surface
class UploadTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.root=Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        for name in ('data/pdfs','config','jobs','runs'):(self.root/name).mkdir(parents=True,exist_ok=True)
        for name,value in [('data/manifest.json',[]),('config/evaluation-splits.json',{'documents':[]}),('config/sealed_signatures.json',[])]:
            common.write(self.root/name,value)
        for module in (registry,common,jobs):self.stack.enter_context(patch.object(module,'ROOT',self.root))
        self.stack.enter_context(patch('pipeline.free_model_pool.FreeModelClient.request',side_effect=AssertionError('upload must never call model')))
        self.data=b'%PDF-test-upload';self.encoded=base64.b64encode(self.data).decode()
        self.signature=self.stack.enter_context(patch.object(registry,'signature',return_value={'pages':1,'sec_codes':[],
            'text_sha256':'text','render_sha256':'render'}))
        self.detect=self.stack.enter_context(patch.object(registry,'classify_pdf',return_value=classifier.classify_text('关于中标重大项目的公告')))

    def upload(self,kind='auto'):
        return registry.import_pdf('announcement.pdf',self.encoded,kind)

    def test_auto_default_manual_and_dedup(self):
        row=self.upload();self.assertEqual('bid',row['doc_type']);self.assertEqual('native_pdf_title',row['classification']['method'])
        self.assertTrue(self.upload()['deduplicated']);self.assertEqual(1,self.detect.call_count)
        with self.assertRaises(ValueError):self.upload('pledge')
        self.assertEqual([],list((self.root/'jobs').glob('*/job.json')))

    def test_business_registration_rejects_reserved_validation_copies(self):
        import hashlib
        row={'announcement_id':'reserved-validation','sha256':hashlib.sha256(self.data).hexdigest(),'filename':'reserved.pdf','doc_type':'bid','split':'validation','legacy_split':'validation','effective_split':'validation'}
        path=self.root/'config/evaluation-splits.json';common.write(path,{'documents':[row]})
        with self.assertRaisesRegex(PermissionError,'冻结验证'):registry.import_pdf('local.pdf',self.encoded,upload_context=True)
        self.signature.assert_not_called();self.detect.assert_not_called()
        row['sha256']='different';common.write(path,{'documents':[row]})
        with self.assertRaisesRegex(PermissionError,'冻结验证'):registry.import_pdf('reserved-validation-renamed.pdf',self.encoded,upload_context=True)
        self.signature.assert_not_called()
        source=b'%PDF-reserved-source';row['sha256']=hashlib.sha256(source).hexdigest();(self.root/'data/pdfs/reserved.pdf').write_bytes(source);common.write(path,{'documents':[row]})
        with self.assertRaisesRegex(PermissionError,'冻结验证'):registry.import_pdf('reencoded.pdf',self.encoded,upload_context=True)
        self.detect.assert_not_called();self.assertFalse((self.root/'data/uploads_manifest.json').exists())
        self.assertEqual(source,(self.root/'data/pdfs/reserved.pdf').read_bytes())

    def test_explicit_manual_type_and_mismatch(self):
        with self.assertRaisesRegex(ValueError,'不符'):self.upload('pledge')
        row=self.upload('bid');self.assertEqual('manual',row['classification']['method'])

    def test_unknown_waits_and_cannot_create_any_job(self):
        self.detect.return_value=classifier.classify_text('关于股份质押及减持计划的公告')
        row=self.upload();self.assertIsNone(row['doc_type'])
        for mode in ('rules','ocr_rules','ocr_llm','ocr_llm_live'):
            with self.assertRaisesRegex(ValueError,'类型待确认'):jobs.create([row['announcement_id']],mode)
        self.assertFalse(list((self.root/'jobs').glob('*/job.json')))
        fixed=registry.set_document_type(row['announcement_id'],'equity',1)
        self.assertEqual('equity',common.load_document(fixed['announcement_id'])[0]['doc_type'])

    def test_correction_is_audited_source_and_old_run_unchanged(self):
        row=self.upload();old={'announcement_id':row['announcement_id'],'doc_type':'bid','status':'completed'}
        common.write(self.root/'runs/old/run.json',old)
        fixed=registry.set_document_type(row['announcement_id'],'equity',1)
        self.assertEqual(2,fixed['classification']['revision']);self.assertEqual('bid',fixed['classification_history'][0]['doc_type'])
        self.assertEqual(old,common.read(self.root/'runs/old/run.json'))
        self.assertEqual(self.data,(self.root/'data/pdfs'/row['filename']).read_bytes())
        self.assertEqual('equity',jobs.create([row['announcement_id']],'rules')['items'][0]['doc_type'])
        with self.assertRaisesRegex(RuntimeError,'已更新'):registry.set_document_type(row['announcement_id'],'pledge',1)

    def test_active_task_blocks_correction(self):
        row=self.upload();jobs.create([row['announcement_id']],'rules')
        with self.assertRaisesRegex(RuntimeError,'排队'):registry.set_document_type(row['announcement_id'],'equity',1)

    def test_resume_old_type_requires_new_task(self):
        row=self.upload();j=jobs.create([row['announcement_id']],'rules');j['status']='interrupted'
        j['items'][0]['status']='failed';common.write(jobs.job_path(j['job_id']),j)
        registry.set_document_type(row['announcement_id'],'equity',1)
        with self.assertRaisesRegex(RuntimeError,'请新建任务'):jobs.start(j['job_id'],resume=True)
        self.assertEqual(j,common.read(jobs.job_path(j['job_id'])))

    def test_fixed_registry_cannot_be_changed(self):
        with self.assertRaises(PermissionError):registry.set_document_type('training','equity',0)

    def test_unsupported_rejected_before_source_or_registry_write(self):
        self.detect.return_value=classifier.classify_text('关于董事会决议的公告')
        with self.assertRaisesRegex(ValueError,'支持范围'):self.upload()
        self.assertFalse((self.root/'data/uploads_manifest.json').exists())
        self.assertFalse(list((self.root/'data/pdfs').iterdir()))

    def test_format_encoding_size_and_page_errors(self):
        for name,encoded,reason in [('x.docx',self.encoded,'仅接受PDF'),('x.pdf','???','编码'),
                ('x.pdf',base64.b64encode(b'not pdf').decode(),'PDF'),
                ('x.pdf',base64.b64encode(b'%PDF-'+b'x'*(25*1024*1024)).decode(),'25MB')]:
            with self.subTest(name=name,reason=reason):
                with self.assertRaisesRegex(ValueError,reason):registry.import_pdf(name,encoded)
        self.signature.side_effect=RuntimeError('encrypted')
        with self.assertRaisesRegex(ValueError,'损坏、加密'):self.upload()
        self.signature.side_effect=ValueError('PDF页面数必须为1到80')
        with self.assertRaisesRegex(ValueError,'80'):self.upload()

    def test_sealed_hash_stops_before_signature_or_ocr(self):
        common.write(self.root/'config/evaluation-splits.json',{'documents':[{'legacy_split':'test_candidate',
            'effective_split':'quarantined','sha256':hashlib.sha256(self.data).hexdigest(),'announcement_id':'sealed'}]})
        with self.assertRaises(PermissionError):self.upload()
        self.signature.assert_not_called();self.detect.assert_not_called()

    def test_ocr_security_code_respects_company_boundary(self):
        common.write(self.root/'config/evaluation-splits.json',{'documents':[{'legacy_split':'test_candidate',
            'effective_split':'quarantined','sha256':'different','announcement_id':'sealed','sec_code':'000001'}]})
        self.detect.return_value={**self.detect.return_value,'sec_codes':['000001']}
        with self.assertRaises(PermissionError):self.upload()

    def test_http_auto_errors_correction_and_no_processing(self):
        http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
        try:
            with httpx.Client(base_url='http://127.0.0.1:'+str(http.server_port)) as client,\
                 patch.object(jobs,'start',side_effect=AssertionError('registration must not process')) as start:
                first=client.post('/api/upload',json={'filename':'x.pdf','base64':self.encoded})
                self.assertEqual(201,first.status_code);row=first.json()
                result=client.post('/api/document-type',json={'id':row['announcement_id'],'doc_type':'pledge','revision':1})
                self.assertEqual(200,result.status_code);self.assertEqual('pledge',result.json()['doc_type'])
                stale=client.post('/api/document-type',json={'id':row['announcement_id'],'doc_type':'equity','revision':1})
                self.assertEqual(409,stale.status_code)
                invalid=client.post('/api/upload',json={'filename':'x.txt','base64':self.encoded})
                self.assertEqual(400,invalid.status_code);self.assertIn('PDF',invalid.json()['error'])
                start.assert_not_called()
        finally:http.shutdown();http.server_close();thread.join()


if __name__=='__main__':unittest.main()
