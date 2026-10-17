"""Display identity remains separate from business values and local IDs."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pipeline import upload_identity as identity,common

HEADER='证券代码：002428 证券简称：云南锗业 公告编号：2025-068\n云南临沧鑫圆锗业股份有限公司\n关于股东部分股份解除质押的公告\n本公司及董事会保证信息真实\n其他股东某投资有限公司证券代码000001'
NAME='2025-12-18_002428_云南锗业_关于股东部分股份解除质押的公告_1224883203.pdf'

class IdentityTests(unittest.TestCase):
    def extract(self,text=HEADER,filename=NAME,detected=None):
        native=identity.header_identity(text,'native_pdf_header')
        with tempfile.TemporaryDirectory() as directory,patch.object(identity.pdfium,'PdfDocument') as pdf:
            page=pdf.return_value.__enter__.return_value.__getitem__.return_value
            page.get_textpage.return_value.get_text_range.return_value=text
            return identity.extract(b'%PDF-fixture',filename,detected or {},Path(directory))

    def test_three_identifiers_are_distinct(self):
        value=self.extract()
        self.assertEqual('云南锗业',value['company']);self.assertEqual('002428',value['sec_code'])
        self.assertEqual('2025-068',value['announcement_number']);self.assertEqual('1224883203',value['source_announcement_id'])
        self.assertFalse(value['source_id_verified']);self.assertEqual('original_filename',value['source_id_method'])

    def test_renamed_pdf_does_not_invent_source_id(self):
        value=self.extract(filename='公司公告.pdf')
        self.assertEqual('002428',value['sec_code']);self.assertEqual('',value['source_announcement_id'])

    def test_filename_code_company_and_title_must_match(self):
        for name in (NAME.replace('002428','300595'),NAME.replace('云南锗业','其他公司'),NAME.replace('解除质押','增持')):
            with self.subTest(name=name):self.assertEqual('',self.extract(filename=name)['source_announcement_id'])

    def test_body_company_cannot_override_issuer(self):
        self.assertEqual('云南锗业',self.extract()['company'])
        value=self.extract(text='关于其他事项的公告\n本公司及董事会保证信息真实\n证券代码：002428 证券简称：其他公司')
        self.assertEqual('',value['company']);self.assertEqual('',value['sec_code'])

    def test_missing_header_does_not_use_filename_as_proof(self):
        value=self.extract(text='课程第一章\n金融风险识别')
        self.assertEqual('',value['company']);self.assertEqual('',value['source_announcement_id'])

    def test_conflicting_header_is_not_bound(self):
        value=self.extract(text='证券代码：002428\n证券代码：300595\n证券简称：云南锗业\n关于股东部分股份解除质押的公告')
        self.assertTrue(value['conflict']);self.assertEqual('',value['sec_code']);self.assertEqual('',value['source_announcement_id'])

    def test_existing_ocr_reused_without_recognition(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);record='cache/upload-classification/test/title-ocr.json'
            common.write(root/record,{'lines':[{'text':line,'confidence':.99,'bbox':[0,i*20,500,i*20+15]} for i,line in enumerate(HEADER.splitlines())]})
            with patch.object(identity.pdfium,'PdfDocument',side_effect=ValueError('scan fixture')),patch('pipeline.parser_regions.recognize_image',side_effect=AssertionError('no OCR')):
                value=identity.extract(b'%PDF',NAME,{'ocr_record':record},root)
            self.assertEqual('云南锗业',value['company']);self.assertEqual('existing_title_ocr',value['method'])
            common.write(root/record,{'lines':[{'text':'证券代码：002428 证券简称：云南锗业','confidence':.3,'bbox':[0,0,500,20]}]})
            with patch.object(identity.pdfium,'PdfDocument',side_effect=ValueError('scan fixture')):
                self.assertEqual('',identity.extract(b'%PDF',NAME,{'ocr_record':record},root)['company'])

    def test_ocr_record_path_is_restricted(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(identity.pdfium,'PdfDocument',side_effect=ValueError('scan fixture')),patch.object(identity,'read',side_effect=AssertionError('must not read outside title cache')):
            value=identity.extract(b'%PDF',NAME,{'ocr_record':'../../external.json'},Path(directory))
            self.assertEqual('',value['company'])


if __name__=='__main__':unittest.main()
