import copy,unittest
from unittest.mock import patch
from pipeline.rule_protocol import normalize,check
from pipeline.multitype import blank_event,set_field
from pipeline.type_specs import fields
from pipeline.common import ROOT,read
from pipeline.rules_v1417 import rules,transaction_title

class ProtocolTests(unittest.TestCase):
 def test_nonempty_false_and_zero_get_null_reason_not_business_null(self):
  p={'scope_label':'目标公告','scope_reason':'直接原文','events':[{'record_id':'e','pledged_shares':0,'is_extension':False,'null_reasons':{},'evidence':{}}]}
  a,changes=normalize(p,'pledge')
  self.assertEqual(0,a['events'][0]['pledged_shares']);self.assertIs(a['events'][0]['is_extension'],False)
  self.assertIsNone(a['events'][0]['null_reasons']['pledged_shares']);self.assertNotIn('pledged_shares',p['events'][0]['null_reasons'])
  self.assertEqual(2,len(changes))
 def test_null_reason_specific_and_repeat_is_idempotent(self):
  p={'scope_label':'目标公告','events':[{'pledgee':None,'null_reasons':{}}]};a,_=normalize(p,'pledge')
  self.assertIn('pledgee',a['events'][0]['null_reasons']['pledgee']);self.assertEqual((a,[]),normalize(a,'pledge'))
 def test_conflicting_reason_not_silently_repaired(self):
  p={'events':[{'pledgee':'银行','null_reasons':{'pledgee':'未披露'}}]};a,c=normalize(p,'pledge');self.assertEqual(p,a);self.assertEqual([],c)
 def test_missing_value_not_filled(self):
  p={'events':[{'null_reasons':{}}]};a,_=normalize(p,'pledge');self.assertNotIn('pledgee',a['events'][0])
 def test_scope_alias_only_for_empty_non_target(self):
  p={'scope_label':'相关但非目标','events':[]};self.assertEqual('相关但非目标公告',normalize(p,'pledge')[0]['scope_label'])
  p['events']=[{}];self.assertEqual('相关但非目标',normalize(p,'pledge')[0]['scope_label'])
 def test_non_target_events_business_error(self):
  p={'scope_label':'相关但非目标公告','scope_reason':'正文','events':[blank_event('bid','x')]}
  a=check(p,{'pages':[]},'bid');self.assertFalse(a['valid']);self.assertTrue(any(e['category']=='business' for e in a['errors']))
 def test_target_zero_events_does_not_default_pass(self):
  a=check({'scope_label':'目标公告','scope_reason':'原文','events':[]},{'pages':[]},'bid');self.assertFalse(a['valid'])
 def test_quality_errors_are_classified(self):
  p={'scope_label':'目标公告','scope_reason':'原文','events':[blank_event('bid','e')]};p['events'][0]['amount']=-1
  self.assertTrue(any(e['category']=='format' for e in check(p,{'pages':[]},'bid')['errors']))
 def test_three_type_non_null_reason_complete(self):
  for kind in ('pledge','bid','equity'):
   e={'record_id':'x',**{f:None for f in fields(kind)},'null_reasons':{}}
   a,_=normalize({'events':[e]},kind);self.assertEqual(set(fields(kind)),set(a['events'][0]['null_reasons']))

class ReceiptTests(unittest.TestCase):
 def source(self):return read(ROOT/'retrieval/sources/1205592572.json')
 def apply(self,d):
  with patch('pipeline.rules_v1417.old_rules',return_value={'scope_label':'待复核','scope_reason':'无事件','events':[]}):return rules(d,'bid')
 def test_truncated_catalog_title_source_still_recognized(self):self.assertTrue(transaction_title(self.source()))
 def test_confirmed_one_event_no_investment_or_share_inference(self):
  p=self.apply(self.source());self.assertEqual(1,len(p['events']));e=p['events'][0]
  self.assertEqual('正式中标',e['event_type']);self.assertIn('毅康公司所属联合体',e['winning_entity'])
  for f in ('amount','company_amount','consortium_share_ratio'):self.assertIsNone(e[f])
 def test_prior_preaward_only_not_formal(self):
  d=self.source();d['pages'][0]['blocks']=[b for b in d['pages'][0]['blocks'] if b['block_id'] not in ('p1_line_16','p1_line_17')]
  self.assertEqual([],self.apply(d)['events'])
 def test_label_alone_not_formal_award(self):
  d=self.source();d['pages'][0]['blocks']=[b for b in d['pages'][0]['blocks'] if b['block_id'] not in ('p1_line_16','p1_line_17','p1_line_14','p1_line_15')]
  self.assertEqual([],self.apply(d)['events'])
 def test_ambiguous_multiple_projects_not_guessed(self):
  d=self.source();b=copy.deepcopy(d['pages'][0]['blocks'][18]);b['block_id']='other';d['pages'][0]['blocks'].append(b)
  self.assertEqual([],self.apply(d)['events'])
 def test_no_id_hardcoding(self):
  d=self.source();d['document']['announcement_id']='other';self.assertEqual(1,len(self.apply(d)['events']))

class ContinuationEvidenceTests(unittest.TestCase):
 def test_empty_continuation_cells_keep_pairs_and_relation(self):
  from pipeline.structure import extract
  d={'pages':[{'page':1,'blocks':[{'block_id':'prev','page':1,'text':'股东'}]}, {'page':2,'blocks':[{'block_id':'cur','page':2,'text':''},{'block_id':'value','page':2,'text':'张三'}]}]}
  adapted=copy.deepcopy(d);adapted['pages'][1]['blocks'][0].update(derived_header=True,source_block_ids=['prev','cur'],text='股东');adapted['cross_page_links']=[]
  r={'events':[{'record_id':'e','evidence':{'shareholder_name':{'block_ids':['cur','value'],'page':[2],'quotes':['股东','张三']}}}],'processing':{}}
  with patch('pipeline.structure.adapt',return_value=adapted),patch('pipeline.structure.baseline_v111.extract',return_value=r),patch('pipeline.structure.baseline_v111.validate',return_value={}):
   p,_=extract(d)
  e=p['events'][0]['evidence']['shareholder_name'];self.assertEqual(['prev','value'],e['block_ids']);self.assertEqual(['股东','张三'],e['quotes']);self.assertEqual([1,2],e['page'])
  self.assertEqual(['cur'],p['processing']['evidence_adapter_trace'][0]['excluded_empty_ids'])

if __name__=='__main__':unittest.main()
