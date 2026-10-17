import unittest,copy
from unittest.mock import patch
from pipeline.closure_v167 import map_candidate
from pipeline.source_completion_v167 import explicit_candidates,role_proven,chinese_date

def doc(text):
 b={'block_id':'b','page':1,'bbox':[0,0,200,20],'block_type':'text_line','text':text}
 return {'pages':[{'page':1,'width':600,'height':800,'blocks':[b]}]},b

class Completion(unittest.TestCase):
 def candidates(self,text,field='shares'):
  d,b=doc(text);c={'text':text,'refs':[b]}
  with patch('pipeline.source_rules_v165.clauses',return_value=[c]):return explicit_candidates({'subject_name':'张甲','event_status':'已完成'},field,d)
 def test_completed_execution_not_current_holdings(self):
  self.assertEqual(1200,self.candidates('张甲通过集中竞价累计增持公司股票1,200股，占公司总股本的0.02%')[0]['value'])
 def test_holdings_do_not_supply_trade(self):self.assertEqual([],self.candidates('张甲累计持有公司股票1,200股'))
 def test_upper_bound_not_execution(self):self.assertEqual([],self.candidates('张甲计划累计增持公司股票不超过1,200股'))
 def test_amount_unit_is_explicit(self):self.assertEqual(65847300,self.candidates('张甲累计增持公司股票1,200股，成交金额为人民币6,584.73万元','amount')[0]['value'])
 def test_percent_once(self):self.assertEqual('0.0002',str(self.candidates('张甲累计增持公司股票1,200股，占公司总股本的0.02%','change_ratio')[0]['value']))
 def test_another_party_cannot_supply_role(self):
  d,_=doc('董事张乙，张甲为普通股东');self.assertFalse(role_proven({'subject_name':'张甲','subject_role':'董事'},d,'董事张乙，张甲为普通股东'))
 def test_explicit_owner_role(self):
  d,_=doc('张甲先生，公司职工代表董事，本次增持');self.assertTrue(role_proven({'subject_name':'张甲','subject_role':'职工代表董事'},d,'张甲先生，公司职工代表董事，本次增持'))
 def test_chinese_footer_date(self):self.assertEqual('2018-11-12',chinese_date('二○一八年十一月十二日'))
 def test_non_date_not_coerced(self):self.assertIsNone(chinese_date('二○一八年度投资情况'))
 def test_identifier_over_shared_header(self):
  d,b=doc('1095日历天');ev={'block_ids':['b'],'quotes':['1095日历天'],'page':[1]}
  es=[{'record_id':str(i),'project_identifier':'DLSG-'+str(i),'duration_raw':'1095日历天','evidence':{'duration_raw':ev}} for i in [2,4]]
  c={'source_event_key':'DLSG-4','value':'1095日历天','evidence':[b]};r=map_candidate(c,'duration_raw',es,d,[])
  self.assertEqual(['4'],r['event_ids']);self.assertEqual('已修复',r['status'])
 def test_independent_equal_identifier_rows_remain_ambiguous(self):
  d,b=doc('1200');ev={'block_ids':['b'],'quotes':['1200'],'page':[1]}
  es=[{'record_id':str(i),'project_identifier':'包1','shares':1200,'evidence':{'shares':ev}} for i in [1,2]]
  r=map_candidate({'source_event_key':'包1','value':1200,'evidence':[b]},'shares',es,d,[]);self.assertEqual('证据不足',r['status'])
 def test_no_value_equivalence_for_false_zero(self):
  d,b=doc('0');e={'record_id':'e','shares':False,'evidence':{'shares':{'block_ids':['b'],'quotes':['0'],'page':[1]}}}
  self.assertEqual('证据不足',map_candidate({'source_event_key':'公告关联原文','value':0,'evidence':[b]},'shares',[e],d,[])['status'])
 def test_numeric_header_split(self):
  from pipeline.ocr_structure_v167 import split_header_cells
  ls=[{'line_index':1,'bbox':[0,0,20,10],'text':'股数(股)','confidence':.9},{'line_index':2,'bbox':[0,20,20,30],'text':'1200','confidence':.95}]
  t=[{'bbox':[0,0,20,30],'method':'grid','cells':[{'bbox':[0,0,20,30],'row':1,'column':1,'line_indices':[1,2],'text':'股数(股)1200'}]}]
  out,fix=split_header_cells(t,ls);self.assertEqual(['股数(股)','1200'],[c['text'] for c in out[0]['cells']]);self.assertEqual(1,len(fix))
 def test_multiline_date_not_split_as_header(self):
  from pipeline.ocr_structure_v167 import split_header_cells
  t=[{'bbox':[0,0,20,30],'method':'grid','cells':[{'bbox':[0,0,20,30],'row':1,'column':1,'line_indices':[],'text':'2026年6月1日至2026年7月1日'}]}]
  self.assertEqual([],split_header_cells(t,[])[1])
class SourceSafety(unittest.TestCase):
 def test_parent_is_not_consortium_member(self):
  from pipeline.source_completion_v167 import bid
  from pipeline.multitype import blank_event,set_field
  d,b=doc('甲集团股份有限公司（以下简称“本公司”），本公司控股子公司乙科技有限公司（以下简称“乙公司”）所属联合体中标。')
  e=blank_event('bid','r');set_field(e,'winning_entity','本公司控股子公司乙公司所属联合体',[b]);bid({'events':[e]},d)
  self.assertEqual('乙科技有限公司',e['consortium_members']);self.assertNotIn('甲集团',e['consortium_members'])
 def test_note_members_are_not_replaced_by_short_winner(self):
  from pipeline.source_completion_v167 import bid
  from pipeline.multitype import blank_event,set_field
  d,b=doc('牵头方乙科技有限公司联合体中标。');e=blank_event('bid','r');set_field(e,'winning_entity','牵头方乙科技有限公司联合体',[b]);set_field(e,'consortium_members','乙科技有限公司；丙建设有限公司',[b]);bid({'events':[e]},d)
  self.assertEqual('乙科技有限公司；丙建设有限公司',e['consortium_members'])
 def test_full_responsibility_company_alias(self):
  from pipeline.equity_sources_v1420 import aliases
  d,b=doc('中国甲实业（集团）有限责任公司（以下简称“甲实业”）');a=aliases(d)[0]
  self.assertEqual('中国甲实业(集团)有限责任公司',a['full'])
 def test_recipient_name_excludes_transfer_verb(self):
  from pipeline.equity_sources_v1420 import aliases
  d,b=doc('转让给中国乙集团有限责任公司（以下简称“乙集团”）');self.assertEqual('中国乙集团有限责任公司',aliases(d)[0]['full'])
 def test_party_key_prevents_wrong_shared_header_match(self):
  d,b=doc('张甲和张乙');es=[{'record_id':n,'subject_name':n,'shares':100,'evidence':{'shares':{'block_ids':['b'],'quotes':[b['text']],'page':[1]}}} for n in ('张甲','张乙')]
  r=map_candidate({'source_event_key':'张乙','value':100,'evidence':[b]},'shares',es,d,[]);self.assertEqual(['张乙'],r['event_ids'])
 def test_complete_procurement_code_avoids_same_package_mix(self):
  from pipeline.closure_v167 import pick
  d,b=doc('共享段落');es=[{'record_id':'a','project_identifier':'SG2409-1101-11001包3'},{'record_id':'b','project_identifier':'SG2482-1101-12206包3'}]
  c={'source_event_key':'二次设备包3'};ref=[{**c,'project_identifier':'SG2482-1101-12206 二次设备包3'}]
  self.assertEqual('b',pick(c,'amount',es,d,ref)[0][0]['record_id'])
 def test_equal_names_independent_rows_not_auto_paired(self):
  d,b=doc('张甲');es=[{'record_id':str(i),'subject_name':'张甲','shares':100,'evidence':{}} for i in (1,2)]
  self.assertEqual('证据不足',map_candidate({'source_event_key':'张甲','value':100,'evidence':[b]},'shares',es,d,[])['status'])
 def test_footer_signature_with_spaced_board(self):
  from pipeline.source_completion_v167 import bid
  from pipeline.multitype import blank_event
  d,b=doc('董 事 局');b2={**b,'block_id':'d','bbox':[0,30,200,50],'text':'二○一八年十一月十二日'};d['pages'][0]['blocks'].append(b2);e=blank_event('bid','r');bid({'events':[e]},d)
  self.assertEqual('2018-11-12',e['announcement_date'])
 def test_deskew_rejects_single_line(self):
  from pipeline.ocr_structure_v167 import skew_matrix
  self.assertIsNone(skew_matrix([[[0,0],[200,5],[200,20],[0,15]]],600,800)[0])
 def test_inverse_mapping_is_identity_for_identity_matrix(self):
  import numpy as np
  from pipeline.ocr_structure_v167 import inverse_box
  self.assertEqual([1,2,30,40],inverse_box([1,2,30,40],np.array([[1.,0.,0.],[0.,1.,0.]])))
 def test_paragraph_not_borderless_table(self):
  from pipeline.ocr_structure_v167 import borderless_tables
  self.assertEqual([],borderless_tables([{'text':'股东减持了100股，占比0.1%','bbox':[0,0,400,20]}],[],[600,800]))
if __name__=='__main__':unittest.main()
