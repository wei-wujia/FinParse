import unittest,copy
from workspace import *
from source_relations import *
from pipeline.release_product_rows import source_product_rows
OLD=OUT/"tests/fixtures/old"

class SourceTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):install()
 def doc(self,aid):return read(OUT/'history'/aid/'parsed.json')
 def original(self,aid):return read(OLD/aid/'final.json')
 def test_trade_row_binds_name_time_and_unit(self):
  d=self.doc('1225570875');e=self.original('1225570875')['payload']['events'][0]
  for field,value in [('shares',39900),('price',18.39),('change_ratio',0.000098)]:
   cs=direct_trade_cells(e,field,d);self.assertEqual(1,len(cs));self.assertEqual(Decimal(str(value)),cs[0]['value']);self.assertTrue(any(norm(r['text'])=='李明' for r in cs[0]['refs']))
 def test_wrong_subject_not_borrowed(self):
  d=self.doc('1225570875');e=self.original('1225570875')['payload']['events'][0];e['subject_name']='张三'
  self.assertEqual([],direct_trade_cells(e,'shares',d))
 def test_plan_limit_not_actual_quantity(self):
  d=self.doc('1225384323');p,t,b=construct_plans(d)
  self.assertEqual(8,len(p['events']));self.assertEqual(8,len({x['transaction_anchor'] for x in t}));self.assertEqual(8,len(b))
  self.assertEqual([1000000,200000,650000,250000,250000,250000,250000,250000],[x['value'] for x in b])
  for e in p['events']:
   for field in ('shares','amount','change_ratio','date_start','date_end','holding_after'):self.assertIsNone(e[field])
  self.assertTrue(check(p,d,'equity',t)['valid'])
 def test_micro_ratio_and_cross_page_name(self):
  p,t,b=construct_plans(self.doc('1225384323'));e=next(e for e in p['events'] if e['subject_name']=='史晓明')
  self.assertEqual(27,e['holding_before']);self.assertEqual(1e-8,e['holding_ratio_before']);self.assertTrue(all(e['evidence'][f]['page']==[2] for f in ('subject_name','subject_role','holding_before')))
 def test_product_groups_and_subjects_are_not_summed(self):
  d=self.doc('1221600871');p,t,a=source_product_rows(d,self.original('1221600871')['payload']);self.assertEqual(10,len(p['events']))
  self.assertEqual(10,len({x['transaction_anchor'] for x in t}));self.assertEqual(7,sum(e['winning_entity']=='许继电气股份有限公司' for e in p['events']))
  self.assertEqual(1,sum(e['winning_entity']=='许继电源有限公司' for e in p['events']));self.assertEqual(2,sum(e['winning_entity']=='许继德理施尔电气有限公司' for e in p['events']))
  self.assertTrue(all(e['amount']<1338000000 for e in p['events']));self.assertEqual(1085718700,p['events'][0]['amount']);self.assertIn('包1、包3',p['events'][1]['project_name'])
  self.assertEqual([2],p['events'][8]['evidence']['amount']['page']);self.assertEqual([1,2],p['events'][8]['evidence']['project_name']['page'])
 def test_transfer_roles_require_the_named_predicate(self):
  d=self.doc('1225568376');p=self.original('1225568376')['payload'];bs=blocks(d);refs=[bs['p1_line_'+str(i)] for i in range(8,13)]
  self.assertTrue(all(party_role(e,refs,d) for e in p['events']))
  bad=copy.deepcopy(p['events'][0]);bad['subject_name']='同仁堂集团';self.assertFalse(party_role(bad,refs,d))
  bad['subject_name']='光大实业';self.assertFalse(party_role(bad,[bs['p1_line_10']],d))
 def test_aggregate_never_assigned_or_subtracted(self):
  r=read(OUT/'tests/fixtures/candidates/1225337942/candidate.json');self.assertEqual(2,len(r['payload']['events']))
  for e in r['payload']['events']:
   self.assertIsNone(e['shares']);self.assertIsNone(e['change_ratio']);self.assertIsNone(e['shares_raw']);self.assertIsNotNone(e['holding_before'])
  self.assertEqual(2,len({t['transaction_anchor'] for t in r['source_trace']}));self.assertTrue(r['validation']['valid'])
 def test_investment_not_bid_amount(self):
  r=read(OUT/'tests/fixtures/candidates/1223056482/candidate.json');e=r['payload']['events'][0]
  self.assertIsNone(e['amount']);self.assertIsNone(e['company_amount']);self.assertEqual('2024-10-22',e['notification_date']);self.assertTrue(r['valid'])
  self.assertEqual(0,r['additional_disclosures']['current_matter_scope']['events_current_bid'])
 def test_old_delivery_files_unchanged(self):
  for p,h in read(OUT/'tests/fixtures/frozen-input-hashes.json').items():self.assertEqual(h,sha(OUT/p),p)

if __name__=='__main__':unittest.main(verbosity=2)
