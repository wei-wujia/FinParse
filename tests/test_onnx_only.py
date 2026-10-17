"""Backend retirement must not hide parse failures or break old format readers."""
import ast
import copy
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.common import CONFIG, ROOT, read
from pipeline.ocr_config import validate

class OnnxOnlyTests(unittest.TestCase):
    def test_current_environment_is_onnx_cpu(self):
        validate(CONFIG['ocr'])
        for name in ('paddle', 'paddleocr', 'paddlex'):
            self.assertIsNone(importlib.util.find_spec(name))
        self.assertFalse(any('paddle' in x.lower() for x in (ROOT/'requirements-lock.txt').read_text().splitlines()))

    def test_retired_engines_are_rejected_before_loading_any_document(self):
        from pipeline.parser_regions import parse
        from pipeline.parser_v132_compat import parse as legacy_parse
        from pipeline.ocr_worker import Engine
        for engine in ('paddle_structure', 'paddle_mobile', 'unknown'):
            cfg=copy.deepcopy(CONFIG['ocr']);cfg['engine']=engine
            with patch.dict(CONFIG, {'ocr':cfg}), patch('pipeline.parser_regions.load_document', side_effect=AssertionError('must reject before cache/document loading')):
                with self.assertRaisesRegex(ValueError, '已停用'):parse('invalid')
                with self.assertRaisesRegex(ValueError, '已停用'):legacy_parse('invalid')
                with self.assertRaisesRegex(ValueError, '已停用'):Engine(cfg)

    def test_no_gpu_or_retired_fallback_configuration(self):
        for changes in ({'device':'gpu'}, {'fallback_engine':'paddle_structure'}, {'fallback_python':'other.exe'}, {'paddle_root':'old'}, {'enable_mkldnn':True}, {'cpu_threads':0}, {'cpu_threads':True}):
            cfg={**CONFIG['ocr'], **changes}
            with self.subTest(changes=changes), self.assertRaises(ValueError):validate(cfg)
        cfg={**CONFIG['ocr'], 'enable_mkldnn':False}
        self.assertIs(validate(cfg), cfg)  # Old disabled config remains readable.

    def test_supported_legacy_parse_uses_current_entry(self):
        from pipeline.parser_v132_compat import parse
        with patch('pipeline.parser_regions.parse', return_value={'status':'parsed'}) as current:
            self.assertEqual(parse('fixture', False)['status'], 'parsed')
            current.assert_called_once()

    def test_readonly_legacy_json_preserves_cell_spans_and_source(self):
        from pipeline.parser import convert, Cells
        from pipeline.parser_v132_compat import convert as old_convert
        self.assertIs(convert,old_convert)
        raw={'overall_ocr_res':{'rec_texts':['旧表格'],'rec_scores':[.9],'rec_boxes':[[10,20,50,40]]},
             'table_res_list':[{'pred_html':'<table><tr><td rowspan="2">旧表格</td><td>1</td></tr><tr><td>2</td></tr></table>',
                               'cell_box_list':[[10,20,50,60],[50,20,80,40],[50,40,80,60]]}]}
        blocks,errors=convert(raw,2,100,100,[100,100])
        cells=[b for b in blocks if b['block_type']=='table_cell']
        self.assertEqual(errors,[]);self.assertEqual(len(cells),3)
        self.assertEqual((cells[0]['rowspan'],cells[2]['column']), (2,2))
        self.assertEqual(cells[0]['engine'],'PP-StructureV3')  # Historical provenance, not new OCR.

    def test_active_modules_do_not_import_retired_runtime(self):
        for file in ('ocr_worker.py','parser.py','parser_regions.py','parser_v132_compat.py','legacy_ocr_format.py'):
            tree=ast.parse((ROOT/'pipeline'/file).read_text(encoding='utf-8'))
            for n in ast.walk(tree):
                names=[a.name for a in n.names] if isinstance(n,ast.Import) else [n.module or ''] if isinstance(n,ast.ImportFrom) else []
                self.assertFalse(any(x.split('.')[0] in ('paddle','paddleocr','paddlex') for x in names),file)

    def test_region_normalization_keeps_coordinates_and_independent_rows(self):
        from pipeline.parser_regions import normalize
        cells=[{'row':r,'column':1,'rowspan':1,'colspan':1,'text':'100','confidence':.95,'bbox':[10,10+20*r,30,25+20*r]} for r in (1,2)]
        result={'engine':'onnx_mobile','versions':{},'lines':[], 'image_size':[200,200], 'tables':[{'cells':cells,'method':'visible_ruled_grid'}]}
        blocks=normalize(result,3,[50,60,150,160],1,0)
        self.assertEqual(len(blocks),2);self.assertNotEqual(blocks[0]['block_id'],blocks[1]['block_id'])
        self.assertEqual(blocks[0]['bbox'],[55.0,75.0,65.0,82.5]);self.assertEqual(blocks[0]['page'],3)

    def test_retired_quality_issue_is_not_reported_as_fixed(self):
        issue=next(x for x in read(ROOT/'history/remaining-issues.json')['items'] if x['id']=='paddle')
        self.assertEqual(issue['status'],'已停用，不纳入当前交付验收')
        self.assertIs(issue['delivery_required'],False)
        old=next(x for x in read(ROOT/'history/v164/previous-issues.json')['items'] if x['id']=='paddle')
        self.assertEqual(old['status'],'未通过；ONNX可用')

if __name__=='__main__':unittest.main()
