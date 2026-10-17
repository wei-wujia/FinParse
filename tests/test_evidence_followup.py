import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from pipeline.common import ROOT, read, write
from pipeline.evidence_followup import records


class EvidenceFollowupTests(unittest.TestCase):
    def fixture(self, root):
        file=root/'evidence-followup/test/source.pdf'
        file.parent.mkdir(parents=True)
        file.write_bytes(b'%PDF-reference-only')
        write(root/'data/multitype_manifest.json',[{'announcement_id':'A','sha256':'original','split':'train'}])
        item={'announcement_id':'A','original_sha256':'original','decision':'retain_pending','accepted_as_field_evidence':False,'conclusion':'待核','sources':[{'path':'evidence-followup/test/source.pdf','sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'url':'https://www.cninfo.com.cn/'}]}
        write(root/'reports/business-evidence-v1621.json',{'documents':[item]})
        return item

    def test_three_cases_stay_pending_and_read_does_not_write(self):
        before=(ROOT/'reports/business-evidence-v1621.json').read_bytes()
        out=records(ROOT)
        self.assertEqual(len(out),3)
        self.assertTrue(all(x['decision']=='retain_pending' and not x['accepted_as_field_evidence'] for x in out.values()))
        self.assertEqual(before,(ROOT/'reports/business-evidence-v1621.json').read_bytes())

    def test_invalid_source_hash_never_enters_projection(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);item=self.fixture(root)
            (root/'evidence-followup/test/source.pdf').write_bytes(b'changed')
            self.assertEqual(records(root),{})

    def test_path_traversal_and_unsafe_link_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);item=self.fixture(root)
            item['sources'][0]['path']='../../outside.pdf'
            item['sources'][0]['url']='javascript:alert(1)'
            write(root/'reports/business-evidence-v1621.json',{'documents':[item]})
            self.assertEqual(records(root),{})

    def test_wrong_original_and_nontraining_boundary_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);self.fixture(root)
            for split,sha in [('frozen','original'),('validation','original'),('train','different')]:
                write(root/'data/multitype_manifest.json',[{'announcement_id':'A','sha256':sha,'split':split}])
                self.assertEqual(records(root),{})

    def test_followup_cannot_authorize_field_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);item=self.fixture(root)
            item['accepted_as_field_evidence']=True
            write(root/'reports/business-evidence-v1621.json',{'documents':[item]})
            self.assertEqual(records(root),{})


if __name__=='__main__':unittest.main()
