import unittest,copy
from unittest.mock import patch
from pipeline.multitype import blank_event,set_field
from pipeline.source_completion_v168 import planned_transfer,project_sections,bid,identity_conflicts
from pipeline.closure_v168 import safe_pick,equivalent168
from pipeline.business_gate_v165 import check

def document(texts):
 bs=[{'block_id':f'b{i}','page':1,'bbox':[0,i*25,500,i*25+20],'block_type':'text_line','text':t} for i,t in enumerate(texts)]
 return {'pages':[{'page':1,'width':600,'height':800,'blocks':bs}]},bs

def contract():
 d,bs=document(['甲方/转让方：甲公司有限公司','乙方/受让方：张甲','甲方依法直接向乙方转让其持有的上市公司1,200股股份（占上市公司总股本0.20%）。','本次股份转让的交易对价总额为12,000元，相应标的股份单价为10元/股。','本次股份转让的交易对价总额为人民币12,000元。','双方同意，在协议中有关本次股份转让实施条件获全部满足的三十个交易日内办理股份过户登记至乙方名下。'])
 es=[]
 for name,role in [('甲公司有限公司','转让方'),('张甲','受让方')]:
  e=blank_event('equity',name)
  for f,v in [('subject_name',name),('subject_role',role),('event_type','协议转让'),('event_status','拟发生')]:set_field(e,f,v,[bs[0]])
  es.append(e)
 return d,es

class Binding(unittest.TestCase):
 def test_both_contract_sides_share_agreed_quantity(self):
  d,es=contract();planned_transfer({'events':es},d);self.assertEqual([1200,1200],[e['shares'] for e in es]);self.assertEqual(['拟发生']*2,[e['event_status'] for e in es])
 def test_counterparty_not_action_person(self):
  d,es=contract();planned_transfer({'events':es},d);self.assertEqual(['张甲','甲公司有限公司'],[e['counterparty'] for e in es])
 def test_condition_window_does_not_become_calendar_date(self):
  d,es=contract();planned_transfer({'events':es},d);self.assertEqual('条件日期',es[0]['date_kind']);self.assertIsNone(es[0]['date_start']);self.assertIsNone(es[0]['date_end'])
 def test_agreed_total_and_price_not_partial_payment(self):
  d,es=contract();d['pages'][0]['blocks'].append({**d['pages'][0]['blocks'][0],'block_id':'partial','text':'乙方应支付人民币6,000元。'});planned_transfer({'events':es},d);self.assertEqual(12000,es[0]['amount']);self.assertEqual(10,es[0]['price']);self.assertEqual('CNY',es[0]['currency'])
 def test_multiple_contract_pairs_rejected(self):
  d,es=contract();d['pages'][0]['blocks'].append({**d['pages'][0]['blocks'][0],'block_id':'other','text':'乙方/受让方：张乙'});planned_transfer({'events':es},d);self.assertIsNone(es[0]['shares'])
 def test_holdings_alone_do_not_supply_transfer(self):
  d,es=contract();d['pages'][0]['blocks'][2]['text']='甲方持有上市公司1,200股股份，占公司总股本0.20%。';planned_transfer({'events':es},d);self.assertIsNone(es[0]['shares'])
 def test_unrelated_subject_not_bound_to_contract(self):
  d,es=contract();es[0]['subject_name']='乙公司有限公司';planned_transfer({'events':es},d);self.assertIsNone(es[0]['shares'])
 def test_uncertain_currency_stays_null(self):
  d,es=contract();d['pages'][0]['blocks']=[b for b in d['pages'][0]['blocks'] if '人民币' not in b['text']];planned_transfer({'events':es},d);self.assertIsNone(es[0]['currency'])
 def test_transfer_sides_not_additive(self):
  d,es=contract();planned_transfer({'events':es},d);self.assertTrue(es[0]['contract_party_binding']['duplicate_sides_not_additive'])
 def test_project_section_stops_before_other_project(self):
  d,bs=document(['1．甲高速','计划施工工期36个月','2．乙高速','建设工期18个月']);r=project_sections(d,{'甲高速','乙高速'});self.assertEqual(2,len(r));self.assertEqual(['1．甲高速','计划施工工期36个月'],[b['text'] for b in r[0]['refs']])
 def test_section_stops_before_investment(self):
  d,bs=document(['1．甲高速','计划施工工期36个月','（二）本次出资','出资期限6个月']);self.assertEqual(2,len(project_sections(d,{'甲高速'})[0]['refs']))
 def test_defect_liability_not_duration(self):
  d,bs=document(['1．甲高速','缺陷责任期24个月']);e=blank_event('bid','r');e['project_name']='甲高速 施工一标段';bid({'events':[e]},d);self.assertIsNone(e['duration_raw'])
 def test_project_duration_only_applies_named_project(self):
  d,bs=document(['1．甲高速','计划施工工期36个月','2．乙高速','建设工期18个月']);es=[blank_event('bid',n) for n in ('甲','乙')];es[0]['project_name']='甲高速 施工一标段';es[1]['project_name']='乙高速 施工一标段';bid({'events':es},d);self.assertEqual(['计划施工工期36个月','建设工期18个月'],[e['duration_raw'] for e in es])
 def test_company_share_never_supplies_total(self):
  d,bs=document(['子公司合同金额100元']);e=blank_event('bid','r');e.update(project_name='甲高速 施工一标段',company_amount=100);bid({'events':[e]},d);self.assertIsNone(e['amount']);self.assertIn('不将子公司份额',e['null_reasons']['amount'])
 def test_cowinners_do_not_prove_consortium(self):
  d,bs=document(['甲公司、乙公司']);e=blank_event('bid','r');e.update(project_name='甲高速 施工一标段',winning_entity='甲公司、乙公司');bid({'events':[e]},d);self.assertIsNone(e['consortium_members']);self.assertIn('不等于联合体',e['null_reasons']['consortium_members'])
 def test_shifted_brackets_only_raise_conflict(self):
  d,bs=document(['甲苏州（集团）有限公司（以下简称“甲苏州”）']);e={'subject_name':'甲（苏州）集团有限公司'};self.assertEqual(1,len(identity_conflicts(e,d)))
 def test_literal_same_name_not_conflict(self):
  d,bs=document(['甲苏州（集团）有限公司（以下简称“甲苏州”）']);self.assertEqual([],identity_conflicts({'subject_name':'甲苏州（集团）有限公司'},d))
 def test_source_identity_conflict_blocks_raw_model_without_flag(self):
  d,bs=document(['甲苏州（集团）有限公司（以下简称“甲苏州”）']);e=blank_event('equity','e');e.update(subject_name='甲（苏州）集团有限公司',event_type='增持',event_status='进行中');r=check({'scope_label':'目标公告','events':[e]},d,'equity',[]);self.assertTrue(any('全称冲突' in x['reason'] for x in r['errors']))
 def test_missing_named_key_never_matches_other_shared_quote(self):
  d,bs=document(['张甲和张乙']);es=[{'record_id':'a','subject_name':'张甲','evidence':{'shares':{'block_ids':['b0']}}}];hits,_=safe_pick({'source_event_key':'张乙','evidence':[bs[0]],'value':100},'shares',es,d,[]);self.assertEqual([],hits)
 def test_same_names_independent_rows_stay_ambiguous(self):
  d,bs=document(['张甲']);hits,_=safe_pick({'source_event_key':'张甲','value':100},'shares',[{'subject_name':'张甲'},{'subject_name':'张甲'}],d,[]);self.assertEqual(2,len(hits))
 def test_legacy_named_event_suffix_requires_status(self):
  d,bs=document(['张甲']);e={'subject_name':'张甲','event_type':'减持','event_status':'拟发生'};self.assertEqual([e],safe_pick({'source_event_key':'张甲-减持计划'},'shares',[e],d,[])[0]);self.assertEqual([],safe_pick({'source_event_key':'张甲-增持完成'},'shares',[e],d,[])[0])
 def test_note_label_not_business_name_difference(self):
  d,bs=document(['联合体牵头方乙公司【注1】']);self.assertTrue(equivalent168({'value':'乙公司'},'winning_entity',{'winning_entity':'联合体牵头方乙公司【注1】'},d))
 def test_company_raw_header_order_same_value_only(self):
  d,bs=document(['100元']);self.assertTrue(equivalent168({'value':'子公司合同金额100元'},'company_amount_raw',{'company_amount_raw':'100 子公司合同金额（元）','company_amount':100},d));self.assertIsNone(equivalent168({'value':'子公司合同金额101元'},'company_amount_raw',{'company_amount_raw':'100 子公司合同金额（元）','company_amount':100},d))
 def test_share_label_cannot_prove_lot_total(self):
  d,bs=document(['子公司合同金额100元']);e=blank_event('bid','e');e.update(winning_entity='乙公司',event_type='合同签订',event_status='已签约');set_field(e,'amount',100,bs);set_field(e,'amount_scope','合同金额',bs);r=check({'scope_label':'目标公告','events':[e]},d,'bid',[]);self.assertTrue(any('只能证明公司份额' in x['reason'] for x in r['errors']))
 def test_explicit_consortium_total_is_accepted(self):
  d,bs=document(['子公司合同金额100元，该标段合同金额总计200元。']);e=blank_event('bid','e');e.update(winning_entity='乙公司',event_type='合同签订',event_status='已签约');set_field(e,'amount',200,bs);set_field(e,'amount_scope','联合体总额',bs);self.assertTrue(check({'scope_label':'目标公告','events':[e]},d,'bid',[])['valid'])
 def test_cowinner_names_are_not_consortium_proof(self):
  d,bs=document(['中标子公司甲公司、乙公司']);e=blank_event('bid','e');e.update(winning_entity='甲公司、乙公司',event_type='合同签订',event_status='已签约');set_field(e,'consortium_members','甲公司；乙公司',bs);r=check({'scope_label':'目标公告','events':[e]},d,'bid',[]);self.assertTrue(any('缺少明确联合体关系' in x['reason'] for x in r['errors']))
