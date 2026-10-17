import copy,tempfile,unittest
from pathlib import Path
from PIL import Image,ImageDraw
from pipeline.source_completion_v169 import role_candidates,ROLE_ORDER,apply
from pipeline.multitype import blank_event
from pipeline.quality_stages_v169 import effective_status
from pipeline.source_chunks import merge
from pipeline.ocr_structure_v169 import header_tokens,borderless_tables
from pipeline.ocr_layout_v169 import layout_context

def doc(texts):
 return {'pages':[{'page':1,'width':600,'height':800,'blocks':[{'block_id':f'b{i}','page':1,'bbox':[10,30+i*25,580,50+i*25],'block_type':'text_line','text':t} for i,t in enumerate(texts)]}]}
def line(text,n,box):return {'line_index':n,'text':text,'confidence':.4,'bbox':box}
class Quality169(unittest.TestCase):
 def test_literal_valid_does_not_override_semantic_failure(self):
  a={'parse_reliability':{'valid':True},'semantic_stage_status':'quality_failed','checkable':True,'structure_passed':True,'evidence':{'numerator':3,'denominator':3},'business':{'valid':True}};self.assertEqual('quality_failed',effective_status('completed',a))
 def test_focal_award_does_not_add_investment_entities(self):
  from pipeline.business_gate_v165 import check
  d=doc(['甲项目中标，公司拟设立投资合伙企业']);d['disclosed_focal_scope_v150']={'disclosed_focal_bid_events':1,'source_ids':['b0']};es=[blank_event('bid',str(i)) for i in range(3)];a=check({'scope_label':'目标公告','events':es},d,'bid',inventory=[{'anchor':'b0','source_ids':['b0']}]);self.assertTrue(any('核心项目' in e['reason'] for e in a['errors']))
 def test_partial_chunk_does_not_apply_whole_document_count(self):
  from pipeline.business_gate_v165 import check
  d=doc(['甲项目中标，公司拟设立投资合伙企业']);d['disclosed_focal_scope_v150']={'disclosed_focal_bid_events':1,'source_ids':['b0']};a=check({'scope_label':'相关但非目标公告','events':[]},d,'bid',inventory=[]);self.assertFalse(any('核心项目' in e['reason'] for e in a['errors']))
 def coverage(self,trace):
  from pipeline.business_gate_v165 import check
  e=blank_event('equity','e');e.update(subject_name='张甲',event_type='增持',event_status='拟发生');return check({'scope_label':'目标公告','events':[e]},doc(['张甲拟增持不低于100万元。']),'equity',inventory=[{'anchor':'b0','source_ids':['b0']}],source_trace=trace)['coverage']
 def test_plan_empty_quantity_covered_by_same_stage_trace(self):self.assertEqual(1,self.coverage([{'record_id':'e','transaction_anchor':'b0'}])['accounted_rows'])
 def test_wrong_row_trace_not_used(self):self.assertEqual(0,self.coverage([{'record_id':'e','transaction_anchor':'other'}])['accounted_rows'])
 def test_duplicate_trace_id_not_silently_chosen(self):self.assertEqual(0,self.coverage([{'record_id':'e','transaction_anchor':'b0'},{'record_id':'e','transaction_anchor':'other'}])['accounted_rows'])
 def test_other_stage_id_cannot_supply_current_anchor(self):self.assertEqual(0,self.coverage([{'record_id':'repaired-e','transaction_anchor':'b0'}])['accounted_rows'])
 def test_quality_panel_rejects_non_target_with_events(self):
  from pipeline.quality_metrics import inspect_payload
  from tests.test_quality_metrics import fixture
  p,d=fixture();p['scope_label']='相关但非目标公告';self.assertFalse(inspect_payload(p,d,'bid')['structure_passed'])
 def test_null_field_keeps_no_affirmative_evidence(self):
  from pipeline.quality_metrics import inspect_payload
  from tests.test_quality_metrics import fixture
  p,d=fixture();p['events'][0]['evidence']['tenderer']=p['events'][0]['evidence']['amount'];self.assertFalse(inspect_payload(p,d,'bid')['structure_passed'])
 def test_actual_controller_priority_over_first_holder(self):
  d=doc(['公司第一大股东张甲。','公司实际控制人张甲。']);rs=role_candidates({'subject_name':'张甲'},d);self.assertEqual('实际控制人',min(rs,key=lambda x:ROLE_ORDER.index(x['value']))['value'])
 def test_negated_identity_is_not_a_role(self):self.assertFalse(role_candidates({'subject_name':'张甲'},doc(['并非实际控制人张甲。'])))
 def test_other_named_holder_not_inherited(self):self.assertFalse(role_candidates({'subject_name':'张乙'},doc(['公司控股股东张甲。'])))
 def test_concert_party_does_not_inherit_controlling_role(self):
  rs=role_candidates({'subject_name':'乙公司'},doc(['控股股东甲公司及其一致行动人乙公司。']));self.assertEqual('控股股东一致行动人',min(rs,key=lambda r:ROLE_ORDER.index(r['value']))['value']);self.assertNotIn('控股股东',{r['value'] for r in rs})
 def test_post_transfer_identity_keeps_transaction_role(self):
  e=blank_event('equity','e');e.update(subject_name='张甲',subject_role='受让方');apply({'events':[e]},doc(['公司控股股东变更为张甲。']),'equity');self.assertEqual('受让方',e['subject_role']);self.assertEqual('控股股东（过户后）',e['additional_identities'][0]['value'])
 def test_post_transfer_other_name_does_not_bind(self):
  e=blank_event('equity','e');e.update(subject_name='张乙',subject_role='受让方');apply({'events':[e]},doc(['公司控股股东变更为张甲。']),'equity');self.assertNotIn('additional_identities',e)
 def test_new_business_failure_overrides_old_completed(self):
  a={'parse_reliability':{'valid':True},'checkable':True,'structure_passed':True,'evidence':{'numerator':3,'denominator':3},'business':{'valid':False}};self.assertEqual('quality_failed',effective_status('completed',a))
 def test_required_region_failure_is_partial(self):self.assertEqual('partial_failure',effective_status('completed',{'parse_reliability':{'valid':False}}))
 def test_offline_recheck_cannot_relabel_interrupted_success(self):self.assertEqual('interrupted',effective_status('interrupted',{'parse_reliability':{'valid':True}}))
 def test_offline_recheck_cannot_erase_original_failed(self):self.assertEqual('failed',effective_status('failed',{}))
 def test_missing_stage_trace_is_explained_not_keyerror(self):
  with self.assertRaisesRegex(ValueError,'同版源锚点'):merge([({'scope_label':'目标公告','events':[{'record_id':'original'}]},[{'record_id':'repair','transaction_anchor':'b'}])])
 def test_independent_equal_rows_are_not_merged(self):
  es=[{'record_id':'a','shares':100},{'record_id':'b','shares':100}];p,t=merge([({'scope_label':'目标公告','events':es},[{'record_id':'a','transaction_anchor':'b1'},{'record_id':'b','transaction_anchor':'b2'}])]);self.assertEqual(2,len(p['events']))
 def test_merged_header_keeps_original_text_and_char_ranges(self):
  raw=line('减持均价(元)减持数量(股)',0,[0,0,200,20]);h=header_tokens([raw],None);self.assertEqual(2,len(h));self.assertEqual(raw['text'],h[1]['token_provenance']['original_text']);self.assertEqual(7,h[1]['token_provenance']['normalized_char_range'][0])
 def test_arbitrary_non_header_is_not_split(self):self.assertEqual([],header_tokens([line('这是相邻段落',0,[0,0,200,20])],None))
 def test_borderless_numbers_without_headers_not_fabricated(self):self.assertEqual([],borderless_tables([line('100',0,[0,30,40,50]),line('200',1,[60,30,100,50])],[],[600,800]))
 def image_case(self,texts,caption,red=True):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td)/'image.png';im=Image.new('RGB',(120,120),'white');ImageDraw.Draw(im).rectangle((20,20,35,35),fill='red' if red else 'black');im.save(p)
   r={'lines':[line(t,i,[20,20,35,35]) for i,t in enumerate(texts)],'tables':[],'table_suspected':False};return layout_context(r,caption,p),r
 def test_single_red_signature_fragment_retained_but_not_key_number(self):
  out,original=self.image_case(['5'],'本页无正文，为签署页');self.assertIn('decorative_number',out['lines'][0]);self.assertEqual('5',out['lines'][0]['text']);self.assertNotIn('decorative_number',original['lines'][0])
 def test_red_business_number_not_ignored(self):self.assertNotIn('decorative_number',self.image_case(['5'],'本次股数')[0]['lines'][0])
 def test_multidigit_signature_number_still_checked(self):self.assertNotIn('decorative_number',self.image_case(['25'],'签署日期')[0]['lines'][0])
 def test_black_signature_number_still_checked(self):self.assertNotIn('decorative_number',self.image_case(['5'],'签署日期',False)[0]['lines'][0])
 def test_ownership_diagram_requires_caption_and_nodes(self):
  texts=['甲公司有限公司','乙公司有限公司','丙公司有限公司','丁公司有限公司','100%','99%','1%'];out,_=self.image_case(texts,'股权控制关系如下');self.assertEqual('ownership_diagram',out['layout_assessment']['kind']);self.assertEqual(len(texts),len(out['lines']))
 def test_percent_table_without_diagram_caption_not_excluded(self):
  texts=['甲公司有限公司','乙公司有限公司','丙公司有限公司','丁公司有限公司','100%','99%','1%'];out,_=self.image_case(texts,'减持表');self.assertNotIn('layout_assessment',out)
 def test_semantic_trade_header_prevents_diagram_exclusion(self):
  texts=['甲公司有限公司','乙公司有限公司','丙公司有限公司','丁公司有限公司','100%','99%','1%','股数'];out,_=self.image_case(texts,'股权控制关系如下');self.assertNotIn('layout_assessment',out)
