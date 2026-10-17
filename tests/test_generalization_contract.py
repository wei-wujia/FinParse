import copy,importlib,json,unittest
from unittest.mock import patch
from pipeline.common import ROOT,read,sha
from pipeline.dependencies import dependency_graph
from pipeline.rule_interface import check

class GeneralizationContractTests(unittest.TestCase):
 def test_all_51_compatibility_modules_are_same_objects(self):
  for old,new in read(ROOT/'config/module-compatibility.json')['aliases'].items():
   with self.subTest(old=old):
    a=importlib.import_module(old);b=importlib.import_module(new);self.assertIs(a,b)
    with patch.object(a,'compatibility_probe',True,create=True):self.assertTrue(b.compatibility_probe)

 def test_formal_graph_has_no_version_implementations_or_aliases(self):
  graph=dependency_graph(ROOT)
  self.assertEqual(graph['compatibility_aliases'],[])
  self.assertEqual(graph['reachable_version_named_implementations'],[])

 def test_new_version_named_formal_module_is_rejected(self):
  from pipeline.dependencies import validate
  with patch('pipeline.dependencies.dependency_graph',return_value={'compatibility_aliases':[],'reachable_version_named_implementations':['pipeline.rule_v999']}):
   with self.assertRaises(AssertionError):validate(ROOT)

 def test_completion_sequence_has_one_order_and_passes_outputs(self):
  from pipeline.source_completion_pipeline import apply
  order=[]
  def step(name):
   def run(payload,doc,kind):order.append(name);return payload+[name]
   return run
  with patch('pipeline.source_completion.apply',side_effect=step('complete')),patch('pipeline.source_binding.apply',side_effect=step('bind')),patch('pipeline.source_context.apply',side_effect=step('context')):
   self.assertEqual(apply([],{},'equity'),['complete','bind','context'])
  self.assertEqual(order,['complete','bind','context'])

 def test_source_normalizers_have_one_definition(self):
  from pipeline import source_text,source_rules,source_completion,source_business,semantic_sources
  for provider in (source_rules,source_completion,source_business,semantic_sources):self.assertIs(provider.norm,source_text.norm)
  self.assertIs(source_rules.unique,source_text.unique)

 def test_frozen_batch_is_training_only_hash_bound_and_separate(self):
  batch=read(ROOT/'config/generalization-batch-v1621.json');freeze=read(ROOT/'provenance/generalization-selection-v1621.json')
  self.assertEqual(len(batch['documents']),8);self.assertEqual(batch['pages'],25)
  self.assertEqual(freeze['selection_sha256'],sha(ROOT/'config/generalization-batch-v1621.json'))
  self.assertFalse(batch['uses_AI_answers_in_model_input']);self.assertFalse(batch['frozen_validation_used'])
  for row in batch['documents']:
   self.assertEqual(row['split'],'train');self.assertFalse(row['prior_real_model_run'])
   self.assertEqual(row['source_parsed_sha256'],sha(ROOT/'runs'/row['run']/'parsed.json'))

 def fixture(self,aid):
  row=next(r for r in read(ROOT/'config/generalization-batch-v1621.json')['documents'] if r['id']==aid)
  folder=ROOT/'runs'/row['run'];result=read(folder/'result.json');payload=result['stages']['final']['payload'];doc=read(folder/'parsed.json')
  self.assertTrue(check(payload,doc,row['kind'])['valid'])
  return copy.deepcopy(payload),doc,row['kind']

 def test_multi_project_omission_is_rejected(self):
  p,d,k=self.fixture('1217774184');p['events'].pop();self.assertFalse(check(p,d,k)['valid'])

 def test_multi_project_duplicate_is_rejected(self):
  p,d,k=self.fixture('1217774184');p['events'].append(copy.deepcopy(p['events'][0]));self.assertFalse(check(p,d,k)['valid'])

 def test_multi_subject_identity_swap_is_rejected(self):
  p,d,k=self.fixture('1225319211');p['events'][0]['subject_name']=p['events'][1]['subject_name'];self.assertFalse(check(p,d,k)['valid'])

 def test_land_transaction_cannot_become_target_award(self):
  p,d,k=self.fixture('1202212279');p['scope_label']='目标公告';self.assertFalse(check(p,d,k)['valid'])

 def test_equity_party_view_omission_is_rejected(self):
  p,d,k=self.fixture('1225361481');p['events'].pop();self.assertFalse(check(p,d,k)['valid'])

 def test_land_scope_has_direct_shared_proof(self):
  from pipeline.source_disclosures import scope_proof
  p,d,k=self.fixture('1202212279');proof=scope_proof(d,k)
  self.assertEqual(proof['scope_label'],'相关但非目标公告');self.assertTrue(proof['source_ids'])

 def test_colonless_correction_markers_exclude_old_table(self):
  from pipeline.table_graph import enrich
  from pipeline.source_rules import pledge
  p,d,k=self.fixture('1224932461');rebuilt=enrich(d)
  self.assertEqual(len(rebuilt['table_structure']['transactions']),1)
  self.assertEqual(len(rebuilt['table_structure']['historical_transactions']),1)
  candidate,inventory=pledge(rebuilt,p)
  self.assertEqual(len(candidate['events']),1);self.assertEqual(len(inventory),1)

 def test_source_reconstruction_must_pass_strict_check(self):
  from pipeline.source_reconstruction import reconstruct
  from pipeline.model_protocol import prepare_document
  p,d,k=self.fixture('1225467409');candidate,trace,links=reconstruct(prepare_document(d,k),k)
  self.assertIsNotNone(candidate);self.assertEqual(len(candidate['events']),1)
  self.assertTrue(links[0]['strict_validation_passed'])

 def test_failed_strict_reconstruction_never_releases_candidate(self):
  from pipeline.source_reconstruction import reconstruct
  p,d,k=self.fixture('1225467409')
  with patch('pipeline.model_protocol.check',return_value={'valid':False,'errors':['deliberate failure']}):
   candidate,trace,links=reconstruct(d,k)
  self.assertIsNone(candidate);self.assertEqual(trace,[]);self.assertEqual(links,[])

if __name__=='__main__':unittest.main()
