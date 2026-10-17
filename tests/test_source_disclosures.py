import copy,json,unittest
from pipeline.common import ROOT,read
from pipeline.source_cache_v1610 import session
from pipeline.source_disclosures import product_rows,lot_rows,single_award,scope_proof,price_fields
from pipeline.source_actuals import completed_plan,repurchase
from pipeline.semantic_sources import clean_rows,issues
from pipeline.multitype import blank_event
from pipeline.business_gate_v165 import check as gate
from pipeline.failure_triage import build


def changed(doc,replacements):
 d=copy.deepcopy(doc)
 for p in d['pages']:
  for b in p['blocks']:
   for a,z in replacements.items():b['text']=b['text'].replace(a,z)
 d['document']['announcement_id']='renamed-training-fixture'
 return d


class SourceDisclosureTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.rows=read(ROOT/'reports/actionable-failures-v1613.json')['remaining_stress']
  cls.docs={r['announcement_id']:read(ROOT/'runs'/r['run_id']/'parsed.json') for r in cls.rows}

 def test_product_rename_and_template_whitespace(self):
  d=changed(self.docs['1224832857'],{'许继电气':'南海设备','换流阀':'转换装置','其中，':'其中,','万元':' 万 元 '})
  with session():rows=product_rows(d)
  self.assertEqual(len(rows),3);self.assertEqual(rows[0]['winning_entity'],'南海设备股份有限公司')
  self.assertIn('转换装置',rows[0]['project_name'])

 def test_equal_prices_do_not_merge_independent_products(self):
  d=changed(self.docs['1224832857'],{'117,407':'13,062.05','21,368.66':'13,062.05'})
  with session():rows=product_rows(d)
  self.assertEqual(len(rows),3);self.assertEqual(len({r['source_semantic_key'] for r in rows}),3)
  self.assertEqual(len({r['amount'] for r in rows}),1)

 def test_other_company_cannot_inherit_named_award(self):
  d=changed(self.docs['1224832857'],{'公司中标':'另一公司中标'})
  with session():self.assertEqual(product_rows(d),[])

 def test_candidate_cannot_become_formal_product_award(self):
  d=changed(self.docs['1224832857'],{'公司中标':'公司拟中标'})
  with session():self.assertEqual(product_rows(d),[])

 def test_aggregate_without_priced_products_is_not_allocated(self):
  d=changed(self.docs['1224832857'],{'其中，中标':'其中，产品报价'})
  with session():self.assertEqual(product_rows(d),[])

 def test_missing_named_issuer_refuses_product_binding(self):
  d=copy.deepcopy(self.docs['1224832857'])
  d['pages'][0]['blocks']=[b for b in d['pages'][0]['blocks'] if b['block_id']!='p1_line_2']
  with session():self.assertEqual(product_rows(d),[])

 def test_shared_gate_rejects_missing_product(self):
  with session():
   p,t=clean_rows(self.docs['1224832857'],'bid');p['events'].pop()
   self.assertTrue(any(x['code']=='semantic_coverage_missing' for x in issues(p,self.docs['1224832857'],'bid')))

 def test_shared_gate_rejects_duplicate_product(self):
  with session():
   p,t=clean_rows(self.docs['1224832857'],'bid');p['events'].append(copy.deepcopy(p['events'][0]))
   self.assertTrue(any(x['code']=='semantic_duplicate' for x in issues(p,self.docs['1224832857'],'bid')))

 def test_renamed_lots_cross_pages_keep_four_views(self):
  d=changed(self.docs['1217563395'],{'DLSG':'NEWLOT','山东':'南海'})
  with session():rows=lot_rows(d)
  self.assertEqual(len(rows),4);self.assertEqual(rows[-1]['project_identifier'],'NEWLOT-6')
  self.assertTrue(any(2 in r['evidence']['amount']['page'] for r in rows))

 def test_expected_company_price_is_direct_not_calculated_share(self):
  with session():rows=lot_rows(self.docs['1217563395'])
  row=next(r for r in rows if r['project_identifier']=='DLSG-5')
  self.assertEqual(row['company_amount'],2585182494.59);self.assertIsNone(row['consortium_share_ratio'])

 def test_old_lots_are_not_new_events(self):
  with session():rows=lot_rows(self.docs['1217960814'])
  self.assertEqual([r['project_identifier'] for r in rows],['DLSG-1'])

 def test_result_and_notice_are_one_view_with_joint_proof(self):
  with session():rows=lot_rows(self.docs['1218546130'])
  self.assertEqual(len(rows),1);self.assertEqual(rows[0]['amount'],5615740000)
  self.assertIn('辽宁省交通规划设计院有限责任公司',rows[0]['consortium_members'])
  self.assertIsNone(rows[0]['company_amount']);self.assertTrue(any('联合体' in q for q in rows[0]['evidence']['consortium_members']['quotes']))

 def test_quoted_bid_and_award_share_are_not_total(self):
  with session():rows=single_award(self.docs['1218193124'])
  self.assertEqual(len(rows),1);e=rows[0]
  self.assertEqual(e['winning_entity'],'北京神州数码云科信息技术有限公司');self.assertEqual(e['event_status'],'候选')
  self.assertIsNone(e['amount']);self.assertIsNone(e['consortium_share_ratio'])

 def test_subsidiary_hkd_no_fx_or_parent_substitution(self):
  with session():rows=single_award(self.docs['1225570531'])
  e=rows[0];self.assertEqual(e['winning_entity'],'华营建筑有限公司');self.assertEqual(e['currency'],'HKD');self.assertEqual(e['amount'],1500000000)

 def test_tenderer_is_not_construction_owner(self):
  with session():e=single_award(self.docs['1225514547'])[0]
  self.assertIn('乌拉特后旗',e['tenderer']);self.assertNotIn('巴彦淖尔市林业',e['tenderer'])

 def test_rate_only_and_investment_do_not_become_award_amount(self):
  for aid in ('1202148385','1202675643','1204114508'):
   with self.subTest(aid=aid),session():self.assertIsNone(single_award(self.docs[aid])[0]['amount'])

 def test_unit_price_never_multiplied(self):
  b=self.docs['1202148385']['pages'][0]['blocks'][0]
  for text in ('成交金额21250000元/年','中标价180元/立方米','投标报价1000000元','项目投资66000万元'):
   e=blank_event('bid','fixture');price_fields(e,text,[b],'项目总额');self.assertIsNone(e['amount'])

 def test_joint_total_is_separate_from_unit_price(self):
  with session():e=single_award(self.docs['1219067412'])[0]
  self.assertEqual(e['amount'],335214000);self.assertIsNone(e['company_amount']);self.assertEqual(e['amount_scope'],'联合体总额')

 def test_land_scope_requires_body_proof(self):
  d=changed(self.docs['1207276901'],{'竞得':'取得意向'})
  with session():self.assertIsNone(scope_proof(d,'bid'))

 def test_land_mixed_with_current_award_vetoes_non_target(self):
  d=copy.deepcopy(self.docs['1207276901']);d['pages'][0]['blocks'][0]['text']+=' 本次收到中标通知书'
  with session():self.assertIsNone(scope_proof(d,'bid'))

 def test_termination_with_actual_transfer_is_not_non_target(self):
  d=copy.deepcopy(self.docs['1225341020']);d['pages'][0]['blocks'][0]['text']+=' 本次完成股份过户'
  with session():self.assertIsNone(scope_proof(d,'equity'))

 def test_duration_adjustment_is_not_new_historical_trade(self):
  with session():proof=scope_proof(self.docs['1224932864'],'equity')
  self.assertEqual(proof['scope_label'],'相关但非目标公告')

 def test_new_purchase_vetoes_duration_only_scope(self):
  d=changed(self.docs['1224932864'],{'存续期延长':'追加增持100股，存续期延长'})
  with session():self.assertIsNone(scope_proof(d,'equity'))

 def test_completed_plan_cannot_infer_plan_dates(self):
  with session():e=completed_plan(self.docs['1224934286'])[0]
  self.assertEqual(e['shares'],43304697);self.assertEqual(e['amount'],111018585.97)
  self.assertIsNone(e['date_start']);self.assertIsNone(e['date_end']);self.assertAlmostEqual(e['change_ratio'],.0054)

 def test_completed_plan_without_actual_shares_refuses_holding_difference(self):
  d=changed(self.docs['1224934286'],{'累计增持公司股份':'累计持有公司股份'})
  with session():self.assertEqual(completed_plan(d),[])

 def test_repurchase_uses_actual_interval_not_expected_capital_table(self):
  with session():e=repurchase(self.docs['1225390462'])[0]
  self.assertEqual(e['shares'],16500050);self.assertEqual(e['date_start'],'2026-06-08');self.assertEqual(e['date_end'],'2026-06-26')
  self.assertIsNone(e['holding_after']);self.assertEqual(e['ratio_denominator'],'公司总股本')

 def test_repurchase_without_actual_interval_stays_unresolved(self):
  d=changed(self.docs['1225390462'],{'实际回购股份时间区间为':'计划回购股份时间区间为'})
  with session():self.assertEqual(repurchase(d),[])

 def test_source_conflict_and_denominator_remain_failures(self):
  for aid in ('1225337942','1225573317'):
   row=next(r for r in self.rows if r['announcement_id']==aid);result=read(ROOT/'runs'/row['run_id']/'result.json')
   p={'scope_label':result['document']['scope_label'],'scope_reason':result['document']['scope_reason'],'events':result['events']}
   with self.subTest(aid=aid),session():self.assertFalse(gate(p,self.docs[aid],'equity')['valid'])

 def test_mixed_stage_total_rejected_even_when_model_supplies_subject(self):
  d=self.docs['1218684699'];p={'scope_label':'目标公告','scope_reason':'候选','events':[{'winning_entity':'方大智源科技股份有限公司','event_type':'正式中标','event_status':'已中标','amount':961000000}]}
  with session():checked=gate(p,d,'bid')
  self.assertFalse(checked['valid']);self.assertEqual(checked['errors'][0]['code'],'mixed_stage_disclosure')

 def test_single_confirmed_award_is_not_mixed_stage_disclosure(self):
  from pipeline.source_disclosures import unresolved_mixed_stages
  with session():self.assertIsNone(unresolved_mixed_stages(self.docs['1225570531'],'bid'))

 def test_all_original_failures_have_real_locations_without_claiming_proof(self):
  for row in self.rows:
   folder=ROOT/'runs'/row['run_id'];result=read(folder/'result.json');p={'scope_label':result['document']['scope_label'],'events':result['events']}
   triage=build(read(folder/'run.json'),read(folder/'validation.json'),self.docs[row['announcement_id']],p)
   for issue in triage['issues']:
    with self.subTest(aid=row['announcement_id'],path=issue['path']):
     self.assertTrue(issue['pages']);self.assertTrue(issue['source_ids']);self.assertIn('sources=',issue['review_url'])
     if issue['location_basis']=='diagnostic_context':self.assertIn('不构成',issue['location_notice'])


if __name__=='__main__':unittest.main()
