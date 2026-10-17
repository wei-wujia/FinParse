import copy,unittest
from pipeline.event_identity import matches,participant_names
from pipeline.source_disclosures import event


class EventIdentityTests(unittest.TestCase):
 def setUp(self):
  self.row={'subject':'甲建筑有限公司，乙设计有限公司','event_type':'正式中标','project':'LOT-1','project_identifier':'LOT-1','amount':100,'participant_roles':{'牵头方':['甲建筑有限公司'],'联合方':['乙设计有限公司']}}
  self.event={'winning_entity':'甲建筑有限公司、乙设计有限公司联合体','event_type':'正式中标','project_name':'某高速公路工程施工一标段(LOT-1)','project_identifier':'LOT-1','amount':100}
 def test_literal_project_id_accepts_full_project_name(self):self.assertTrue(matches(self.event,self.row))
 def test_project_id_conflict_cannot_be_hidden_in_full_name(self):
  self.event['project_identifier']='LOT-2';self.assertFalse(matches(self.event,self.row))
 def test_missing_id_can_use_exact_literal_in_project_name(self):
  self.event['project_identifier']=None;self.assertTrue(matches(self.event,self.row))
 def test_prefix_number_is_not_same_lot(self):
  self.event.update(project_identifier=None,project_name='某工程LOT-10');self.assertFalse(matches(self.event,self.row))
 def test_same_price_and_similar_legal_name_do_not_bind(self):
  self.event['winning_entity']='甲建筑有限责任公司、乙设计有限公司联合体';self.assertFalse(matches(self.event,self.row))
 def test_explicit_leader_swap_rejected(self):
  self.event['winning_entity']='牵头方乙设计有限公司、联合方甲建筑有限公司';self.assertFalse(matches(self.event,self.row))
 def test_member_order_and_separator_do_not_create_different_identity(self):
  self.event['winning_entity']='乙设计有限公司、甲建筑有限公司（联合体）';self.assertTrue(matches(self.event,self.row))
 def test_source_hash_separates_same_local_anchor_across_documents(self):
  block={'page':1,'block_id':'p1_line_1','text':'甲建筑有限公司中标','bbox':[0,0,10,10],'block_type':'text_line'}
  a=event('bid',[block],'甲建筑有限公司','LOT-1',{'source_sha256':'a'})
  b=event('bid',[block],'甲建筑有限公司','LOT-1',{'source_sha256':'b'})
  self.assertNotEqual(a['source_semantic_key'],b['source_semantic_key'])
 def test_relationship_audit_reuses_same_project_identity_as_gate(self):
  from pipeline.semantic_sources import relationships
  final=dict(self.event,record_id='final',project_name='LOT-1',evidence={})
  raw=dict(self.event,record_id='raw')
  doc={'pages':[],'source_sha256':'fixture'}
  report=relationships({'events':[final]},doc,'bid',original={'part_audits':[{'raw_payload':{'events':[raw]}}]})
  self.assertEqual(report['raw_candidate_dispositions'][0]['disposition'],'bound_to_source_view')


if __name__=='__main__':unittest.main()
