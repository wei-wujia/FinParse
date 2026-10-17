"""Development generality checks. No independent labels and no network."""
import unittest,copy,json
from pathlib import Path
from pipeline.common import ROOT,read
from pipeline.semantic_sources import roles,actual_disclosure_rows,product_awards,succession_rows,clean_rows,issues,apply,relationships
from pipeline.source_cache_v1610 import session
from pipeline.failure_triage import build,classify
from pipeline.dependencies import validate,hashes

def replace(doc,mapping):
 def walk(x):
  if isinstance(x,str):
   for a,b in mapping.items():x=x.replace(a,b)
   return x
  if isinstance(x,list):return [walk(a) for a in x]
  if isinstance(x,dict):return {k:walk(v) for k,v in x.items()}
  return x
 return walk(doc)

class Semantics(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  rs=read(ROOT/'reports/complex-training-live-v1612.json')['runs'];cls.docs={r['announcement_id']:read(ROOT/'runs'/r['run_id']/'parsed.json') for r in rs}
 def test_roles_share_exact_proofs(self):
  from pipeline.business_sources_v1610 import role_proofs
  from pipeline.source_completion_v169 import role_candidates
  d=self.docs['1224925558'];subject='皇庭国际集团有限公司'
  with session():
   r=roles(subject,d);self.assertEqual(r,role_proofs(subject,d));self.assertEqual(r,role_candidates({'subject_name':subject},d));self.assertEqual(r[0]['value'],'控股股东一致行动人');self.assertNotIn('控股股东',{x['value'] for x in r})
 def test_rename_and_new_interval(self):
  d=replace(self.docs['1224925558'],{'皇庭':'海东','2025':'2024','2026':'2025'})
  with session():r=actual_disclosure_rows(d)
  self.assertEqual(len(r),1);self.assertEqual(r[0]['subject_name'],'海东国际集团有限公司');self.assertEqual(r[0]['date_start'],'2024-11-14');self.assertAlmostEqual(r[0]['change_ratio'],.009885)
 def test_different_actual_intervals_remain_separate(self):
  a=actual_disclosure_rows(self.docs['1224925558'])[0];b=actual_disclosure_rows(self.docs['1224965483'])[0]
  self.assertEqual(a['subject_name'],b['subject_name']);self.assertNotEqual(a['date_start'],b['date_start']);self.assertNotEqual(a['shares'],b['shares'])
 def test_equal_valued_products_are_independent(self):
  d=replace(self.docs['1225436925'],{'112,763.04':'1,881','9,613.71':'1,881','247.14':'1,881'})
  with session():r=product_awards(d)
  self.assertEqual(len(r),4);self.assertEqual(len({x['amount'] for x in r}),1);self.assertEqual(len({x['source_semantic_key'] for x in r}),4)
 def test_renamed_products_and_companies(self):
  d=replace(self.docs['1225436925'],{'许继电气股份有限公司':'南海设备股份有限公司','河南许继电气开关有限公司':'西岭开关有限公司','换流阀':'转换装置','二次设备':'控制设备'})
  with session():r=product_awards(d)
  self.assertEqual(len(r),4);self.assertEqual(r[-1]['winning_entity'],'西岭开关有限公司');self.assertTrue(any('转换装置' in e['project_name'] for e in r))
 def test_coverage_counts_logical_views_on_shared_physical_lines(self):
  from pipeline.business_gate_v165 import check
  d=self.docs['1225436925']
  with session():
   p,t=clean_rows(d,'bid');a=check(p,d,'bid')['coverage']
   self.assertEqual((a['source_rows'],a['accounted_rows'],a['unresolved_rows']),(4,4,0));self.assertEqual(a['physical_source_rows'],2)
   p['events'].pop();b=check(p,d,'bid')['coverage'];self.assertEqual((b['accounted_rows'],b['unresolved_rows']),(3,1))
 def test_aggregate_does_not_create_product_rows(self):
  d=copy.deepcopy(self.docs['1225436925'])
  for p in d['pages']:p['blocks']=[b for b in p['blocks'] if b['block_id'] not in ('p1_line_11','p1_line_12')]
  self.assertEqual(product_awards(d),[])
 def test_source_coverage_rejects_omission_duplicate_aggregate(self):
  d=self.docs['1225436925']
  with session():
   p,t=clean_rows(d,'bid');self.assertFalse(issues(p,d,'bid'))
   p['events'].pop();self.assertTrue(any(x['code']=='semantic_coverage_missing' for x in issues(p,d,'bid')))
   p,t=clean_rows(d,'bid');p['events'].append(copy.deepcopy(p['events'][0]));self.assertTrue(any(x['code']=='semantic_duplicate' for x in issues(p,d,'bid')))
 def test_contradictory_direct_ratio_rejected(self):
  d=copy.deepcopy(self.docs['1224925558'])
  for p in d['pages']:
   for b in p['blocks']:
    if b['block_id']=='p2_table_1_row_7_cell_6':b['text']='0.9999%'
  self.assertEqual(actual_disclosure_rows(d),[])
 def test_missing_disclosure_subject_not_inferred(self):
  d=copy.deepcopy(self.docs['1224925558'])
  for p in d['pages']:
   for b in p['blocks']:
    if b['block_id']=='p1_table_1_row_2_cell_2':b['text']='待确认'
  self.assertEqual(actual_disclosure_rows(d),[])
 def test_succession_retains_unknown_quantity_and_date(self):
  r=succession_rows(self.docs['1225446431']);self.assertEqual(len(r),1)
  self.assertEqual(r[0]['event_status'],'进行中');self.assertIsNone(r[0]['shares']);self.assertIsNone(r[0]['date_start']);self.assertIsNone(r[0]['date_end'])
 def test_completed_succession_not_pending(self):
  d=replace(self.docs['1225446431'],{'尚未完成':'已经完成'})
  self.assertEqual(succession_rows(d),[])
 def test_quote_scope_enforced_by_program_and_gate(self):
  d=self.docs['1218193124'];r=next(x for x in read(ROOT/'reports/complex-training-live-v1612.json')['runs'] if x['announcement_id']=='1218193124');p=read(ROOT/'runs'/r['run_id']/'result.json')['stages']['final']['payload']
  self.assertTrue(issues(p,d,'bid'));fixed,changes=apply(p,d,'bid');self.assertIsNone(fixed['events'][0]['amount']);self.assertIsNone(fixed['events'][0]['consortium_share_ratio']);self.assertFalse(issues(fixed,d,'bid'));self.assertEqual(fixed['events'][0]['event_status'],'候选')
 def test_source_null_not_execution_failure(self):
  d=self.docs['1225446431'];p,t=clean_rows(d,'equity');q=build({'status':'completed'},{'errors':[]},d,p)
  self.assertFalse(q['issues']);self.assertTrue(q['null_dispositions']);self.assertTrue(all(not x['is_execution_failure'] for x in q['null_dispositions']))
 def test_failure_routing_and_no_automatic_retry(self):
  for message,code in [('HTTP收件不确定','transport_uncertain'),('独立源事项未覆盖','event_coverage'),('法律主体全称冲突','source_conflict')]:
   q=classify(message,{});self.assertEqual(q['code'],code);self.assertFalse(q['automatic_API_retry']);self.assertTrue(q['next_action'])
 def test_dependency_declaration_complete(self):
  self.assertTrue(validate()['complete']);self.assertIn('pipeline/semantic_sources.py',hashes());self.assertIn('config/bid_schema.json',hashes())
 def test_stable_rule_api(self):
  from pipeline.rule_interface import roles as public_roles,source_rows
  self.assertIs(public_roles,roles);self.assertEqual(len(source_rows(self.docs['1225436925'],'bid')),4)
 def test_prompt_and_gate_share_bid_registry(self):
  from pipeline.protocol_v1425 import prepare_document,source_contract
  with session():
   d=prepare_document(self.docs['1225436925'],'bid');views=source_contract(d,'bid')['independent_source_views']
  self.assertEqual(len(views),4);self.assertEqual(len({v['semantic_key'] for v in views}),4);self.assertTrue(all(v['name_refs'] for v in views))
 def test_partial_receipt_cannot_become_success(self):
  from pipeline.response_replay_v1612 import replay
  d=self.docs['1225436925'];original={'part_audits':[],'transport_blocked':True,'planned_parts':2,'received_parts':0}
  out=replay(original,d,'bid');self.assertEqual(out['status'],'quality_failed');self.assertFalse(out['validation']['valid'])
 def test_source_relation_never_joins_documents(self):
  d=self.docs['1224925558'];p,t=clean_rows(d,'equity');a=relationships(p,d,'equity',t)
  other={**d,'source_sha256':'different-document'};b=relationships(p,other,'equity',t)
  self.assertNotEqual(a['views'][0]['view_id'],b['views'][0]['view_id'])
