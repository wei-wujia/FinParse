import unittest,copy,json
from workspace import *
from business_relations import *
from pipeline.protocol_v1425 import check

class BusinessTests(unittest.TestCase):
 def doc(self,aid):return read(OUT/'history'/aid/'parsed.json')
 def candidate(self,aid):return read(OUT/'tests/fixtures/candidates'/aid/'candidate.json')
 @classmethod
 def setUpClass(cls):install_business()
 def change(self,doc,transform):
  d=copy.deepcopy(doc)
  for b in blocks(d).values():b['text']=transform(b['text'])
  return d
 def test_split_currency_intro_binds_all_eight_without_actual_amount(self):
  d=self.doc('1225384323');proof=group_plan_currency(d)
  self.assertTrue(any(b['block_id']=='p2_line_13' for b in proof));self.assertTrue(any(b['block_id']=='p2_line_14' for b in proof))
  c=self.candidate('1225384323');self.assertEqual(8,len(c['payload']['events']))
  for e in c['payload']['events']:
   self.assertEqual('CNY',e['currency']);self.assertIsNone(e['amount']);self.assertIsNone(e['shares'])
   self.assertIn('p2_line_14',e['evidence']['currency']['block_ids'])
  self.assertTrue(check(c['payload'],d,'equity',c['source_trace'])['valid'])
 def test_currency_not_defaulted_from_wan_yuan(self):
  d=self.change(self.doc('1225384323'),lambda s:s.replace('人民','').replace('币310','310'))
  self.assertFalse(group_plan_currency(d))
 def test_currency_other_table_intro_rejected(self):
  d=self.change(self.doc('1225384323'),lambda s:s.replace('拟增持股份的金额情况如下','以下为其他事项'))
  self.assertFalse(group_plan_currency(d))
 def test_three_transfers_are_explicit_values_not_differences(self):
  d=self.doc('1225568376');c=self.candidate('1225568376');es=c['payload']['events']
  self.assertEqual([41180805,41876431,83057236],[e['shares'] for e in es])
  self.assertEqual([None,None,0.2848],[e['change_ratio'] for e in es])
  for e in es:
   cs=completed_transfer_candidates(e,'shares',d);self.assertTrue(cs)
   self.assertTrue(any('完成过户登记' in x['text'] for x in cs[0]['refs']))
   self.assertFalse(any('持股数量' in x['text'] for x in cs[0]['refs']))
  self.assertTrue(check(c['payload'],d,'equity',c['source_trace'])['valid'])
 def test_holdings_alone_cannot_restore_seller_trade(self):
  d=self.change(self.doc('1225568376'),lambda s:s.replace('将其分别持有','仅描述累计持有'))
  e=self.candidate('1225568376')['payload']['events'][0]
  self.assertFalse(completed_transfer_candidates(e,'shares',d))
 def test_completion_total_mismatch_rejected(self):
  d=self.change(self.doc('1225568376'),lambda s:s.replace('83,057,236','83,057,237') if '股股份已' in s else s)
  # Completion amount line and date can straddle blocks; alter the quantity
  # in the actual completion paragraph only, retaining explicit contract values.
  for b in blocks(d).values():
   if b['block_id']=='p2_line_22':b['text']=b['text'].replace('83,057,236','83,057,237')
  e=self.candidate('1225568376')['payload']['events'][0]
  self.assertFalse(completed_transfer_candidates(e,'shares',d))
 def test_wrong_transfer_identity_rejected(self):
  d=self.doc('1225568376');e=copy.deepcopy(self.candidate('1225568376')['payload']['events'][0]);e['subject_name']='同仁堂集团'
  self.assertFalse(completed_transfer_candidates(e,'shares',d))
 def test_ratio_denominator_is_category_not_required_stock_total(self):
  e=self.candidate('1225568376')['payload']['events'][2]
  self.assertEqual('公司总股本',e['ratio_denominator']);self.assertEqual(0.2848,e['change_ratio'])
  self.assertTrue(any('公司股份总数' in s for s in e['evidence']['ratio_denominator']['quotes']))
 def test_focal_historical_bid_not_suppressed_or_promoted_to_today(self):
  c=self.candidate('1223056482');e=c['payload']['events'][0];s=c['additional_disclosures']['current_matter_scope']
  self.assertEqual('目标公告',c['payload']['scope_label']);self.assertEqual('2024-10-22',e['notification_date'])
  self.assertEqual('2025-04-10',e['announcement_date']);self.assertEqual(0,s['events_current_bid'])
  self.assertEqual(1,s['disclosed_focal_bid_events']);self.assertIsNone(e['amount']);self.assertIsNone(e['company_amount']);self.assertIsNone(e['conditions_raw'])
 def test_year_alone_is_not_scope_evidence(self):
  d=self.change(self.doc('1223056482'),lambda s:s.replace('本次出资构','其他事项说').replace('成关联交易','明一般安排'))
  self.assertIsNone(investment_scope(d))
 def test_actual_current_bid_not_classified_as_historical(self):
  d=self.change(self.doc('1223056482'),lambda s:s.replace('2024 年 10 月 22 日','2025 年 10 月 22 日'))
  self.assertIsNone(investment_scope(d))
 def test_unrelated_investment_cannot_inherit_historical_project(self):
  d=self.change(self.doc('1223056482'),lambda s:s.replace('本项目招标文件','另一个项目安排'))
  self.assertIsNone(investment_scope(d))
 def test_canonical_evidence_has_no_illegal_trace_properties(self):
  for aid in ['1225384323','1225568376','1223056482']:
   c=self.candidate(aid);self.assertTrue(c['validation']['valid'])
   for e in c['payload']['events']:
    for ev in e['evidence'].values():self.assertNotIn('provenance',ev)

if __name__=='__main__':unittest.main(verbosity=2)
