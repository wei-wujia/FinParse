import copy,json,unittest
from pathlib import Path
from unittest.mock import patch
from pipeline.common import ROOT,read
from pipeline.reliability_v165 import apply,grid_issues,number_issues
from pipeline.business_gate_v165 import check
from pipeline.source_rules_v165 import value,dates

def cell(i,text,box,row=2,col=1):return {'block_id':i,'page':1,'block_type':'table_cell','bbox':box,'row':row,'column':col,'table_index':1,'text':text,'source':'native'}
def doc(blocks=None):return {'status':'parsed','document':{'title':'fixture'},'pages':[{'page':1,'width':100,'height':100,'blocks':blocks or [],'regions':[],'parse_status':'native','review_flags':[],'image':'data/pages/fixture/p-1.png'}]}
class ReliabilityTests(unittest.TestCase):
    def test_windows_unicode_image_and_printed_empty_cell(self):
        import tempfile,cv2,numpy as np
        from pipeline.ocr_cells_v165 import missing_ink
        with tempfile.TemporaryDirectory(prefix='中文漏格') as folder:
            image=Path(folder)/'原图.png';pixels=np.full((80,120),255,dtype=np.uint8)
            cv2.putText(pixels,'1200',(14,43),cv2.FONT_HERSHEY_SIMPLEX,.7,0,2)
            image.write_bytes(cv2.imencode('.png',pixels)[1].tobytes())
            result={'tables':[{'cells':[{'bbox':[5,5,115,65],'text':''}]}]}
            self.assertEqual(1,len(missing_ink(image,result)))
            result['tables'][0]['cells'][0]['text']='1200'
            self.assertEqual([],missing_ink(image,result))
    def test_truly_empty_image_cell_stays_empty(self):
        import tempfile,cv2,numpy as np
        from pipeline.ocr_cells_v165 import missing_ink
        with tempfile.TemporaryDirectory() as folder:
            image=Path(folder)/'blank.png'
            image.write_bytes(cv2.imencode('.png',np.full((80,120),255,dtype=np.uint8))[1].tobytes())
            self.assertEqual([],missing_ink(image,{'tables':[{'cells':[{'bbox':[5,5,115,65],'text':''}]}]}))
    def test_multitype_continuation_id_failure_preserves_page(self):
        d=doc();d['multitype_structure']={'links':[{'table':'p1:t1','column_measurements':[{'max_boundary_delta':.02,'overlap_ratio':.9}]}]}
        self.assertEqual([1],apply(d)['reliability']['failed_pages'])
    def test_structure_cache_isolated_by_actual_region_failure(self):
        from pipeline.table_graph import structure_key
        d=doc();d['pages'][0]['regions']=[{'region_id':1,'status':'recognized'}]
        key=structure_key(d);d['pages'][0]['regions'][0]['status']='failed'
        self.assertNotEqual(key,structure_key(d))
    def test_conflicting_number_is_required_failure(self):
        d=doc();d['pages'][0]['regions']=[{'region_id':1,'status':'recognized','number_reviews':[{'text':'1,200','alternative':'7,200','status':'识别冲突，待复核'}]}]
        a=apply(d);self.assertEqual('partial_failure',a['status']);self.assertEqual([1],a['reliability']['failed_pages']);self.assertEqual('parsed',d['status'])
    def test_consistent_but_low_confidence_is_not_success(self):
        self.assertTrue(number_issues([{'status':'两次一致，保留置信度','alternative_confidence':.61}]))
    def test_agreed_high_confidence_keeps_trace(self):
        self.assertEqual([],number_issues([{'status':'两次一致，保留置信度','alternative_confidence':.99}]))
    def test_empty_cells_do_not_imply_failure(self):
        self.assertEqual([],grid_issues([], [cell('a','',[0,0,30,30])]))
    def test_detected_glyph_in_empty_cell_is_lost_text(self):
        self.assertEqual('lost_cell_text',grid_issues([{'text':'1200','bbox':[5,5,20,20]}],[cell('a','',[0,0,30,30])])[0]['code'])
    def test_merged_geometry_does_not_create_false_hole(self):
        cs=[cell('a','',[0,0,30,30]),cell('b','1200',[0,0,30,60])]
        self.assertEqual([],grid_issues([{'text':'1200','bbox':[5,5,20,20]}],cs))
    def test_failed_region_retains_image_and_reason(self):
        d=doc();d['pages'][0]['regions']=[{'region_id':1,'status':'failed','error':'timeout','image':'data/ocr_images/failure.png'}]
        a=apply(d);f=a['reliability']['findings'][0];self.assertEqual('timeout',f['reason']);self.assertEqual('data/ocr_images/failure.png',f['image'])
    def test_bad_continuation_rejected(self):
        d=doc();d['table_structure']={'links':[{'table':'p1t1','proof':{'previous_bottom_fraction':.9,'current_top_fraction':.1,'edge_delta_max':.02,'minimum_overlap':.9}}]}
        self.assertFalse(apply(d)['reliability']['valid'])
    def test_numeric_native_conflict_not_silent_success(self):
        d=doc();d['pages'][0]['native_ocr_conflicts']=[{'native_ids':['native'],'ocr_candidate':cell('ocr','123',[0,0,20,20])}]
        self.assertEqual('partial_failure',apply(d)['status'])
    def test_retry_validation_precedes_cached_document(self):
        from pipeline.parser_regions import parse
        with self.assertRaisesRegex(ValueError,'无效重试页码'):parse('1225278254',False,retry_pages=[False])
    def test_required_header_failure_is_partial(self):
        d=doc();d['table_structure']={'reviews':[{'status':'header_crop_failed','page':1,'reason':'low confidence'}]}
        self.assertEqual('partial_failure',apply(d)['status'])

class BusinessTests(unittest.TestCase):
    def event(self):return {'record_id':'e','event_type':'新增质押','event_status':'已发生','shareholder_name':'甲','pledged_shares':1200,'evidence':{'pledged_shares':{'block_ids':['q','h']}}}
    def test_same_quantities_separate_rows_not_duplicates(self):
        e=self.event();e['source_anchor']='q1';f=copy.deepcopy(e);f['record_id']='f';f['source_anchor']='q2'
        r=check({'events':[e,f]},doc(),'pledge',[{'anchor':k,'source_ids':[k]} for k in ('q1','q2')]);self.assertTrue(r['valid'])
    def test_duplicate_source_transaction_is_rejected(self):
        e=self.event();e['source_anchor']='q';f=copy.deepcopy(e);f['record_id']='f'
        self.assertFalse(check({'events':[e,f]},doc(),'pledge',[{'anchor':'q','source_ids':['q']}])['valid'])
    def test_missing_row_not_certified(self):
        self.assertFalse(check({'events':[]},doc(),'pledge',[{'anchor':'missing','source_ids':['missing']}])['valid'])
    def test_wrong_share_unit(self):
        e=self.event();d=doc([cell('h','本次质押数量（万股）',[0,0,30,10],1),cell('q','1.2',[0,10,30,20])]);self.assertFalse(check({'events':[e]},d,'pledge',[])['valid'])
    def test_percentage_scaled_exactly_once(self):
        e=self.event();e['pledged_shares']=None;e['shareholder_holding_ratio']=.12;e['evidence']['shareholder_holding_ratio']={'block_ids':['q','h']}
        d=doc([cell('h','占其所持股份比例',[0,0,30,10],1),cell('q','12%',[0,10,30,20])]);self.assertTrue(check({'events':[e]},d,'pledge',[])['valid']);e['shareholder_holding_ratio']=12;self.assertFalse(check({'events':[e]},d,'pledge',[])['valid'])
    def test_plan_limit_cannot_be_actual(self):
        e={'event_type':'减持','subject_name':'甲','event_status':'已完成','shares':1000,'evidence':{'shares':{'block_ids':['q']}}}
        self.assertFalse(check({'events':[e]},doc([cell('q','计划不超过1000股',[0,0,30,20])]),'equity',[])['valid'])
    def test_money_and_dates_not_guessed(self):
        self.assertEqual(65847300,value('6,584.73','万元'));self.assertEqual(.0013,value('0.13%',ratio=True));self.assertEqual([],dates('9999年1月1日'));self.assertEqual([],dates('2026年2月31日'))
    def test_release_type_cannot_imply_false_extension(self):
        e=self.event();e['is_extension']=False;e['evidence']['is_extension']={'block_ids':['q']}
        self.assertFalse(check({'events':[e]},doc([cell('q','解除质押',[0,0,20,20])]),'pledge',[])['valid'])
    def test_zero_false_null_still_distinct(self):
        self.assertEqual(0,value('0','万股'));self.assertIsNone(value('—','万股'))
    def test_automatic_modules_never_read_review_answers(self):
        import ast
        for name in ('source_rules_v165.py','business_gate_v165.py','reliability_v165.py','native_cells_v165.py'):
            text=(ROOT/'pipeline'/name).read_text(encoding='utf-8');ast.parse(text)
            self.assertNotIn('reviews/v163',text);self.assertNotIn('review_integration_v165',text)

if __name__=='__main__':unittest.main()
