import tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from pipeline import retrieval as r
from pipeline.common import write,read

class AutoIndexTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/'release';self.folder=self.root/'retrieval';self.folder.mkdir(parents=True)
  self.patch=patch.multiple(r,ROOT=self.root,FOLDER=self.folder);self.patch.start()
  self.client=patch.object(r,'Client');self.cls=self.client.start();self.cls.return_value.selected.return_value={'model':'new','dimension':2}
 def tearDown(self):self.client.stop();self.patch.stop();self.tmp.cleanup()
 def active(self,model='old',dim=2):write(self.folder/'active.json',{'model':model,'dimension':dim})
 def test_matching_model_does_not_build(self):
  self.active('new')
  with patch.object(r,'build') as build:self.assertEqual(r.reconcile_index()['state'],'ready');build.assert_not_called()
 def test_switch_builds_and_records_once(self):
  self.active()
  def build():self.active('new');return {'model':'new','generation':'g'}
  with patch.object(r,'build',side_effect=build) as fn:
   self.assertEqual(r.reconcile_index()['state'],'completed');self.assertEqual(r.reconcile_index()['state'],'ready');self.assertEqual(fn.call_count,1)
  self.assertEqual(next(iter(read(self.folder/'auto-update.json')['attempts'].values()))['previous_model'],'old')
 def test_failed_attempt_is_not_repeated_even_after_restart(self):
  self.active()
  with patch.object(r,'build',side_effect=RuntimeError('发送不确定')) as fn:
   self.assertEqual(r.reconcile_index()['state'],'failed');self.assertEqual(r.reconcile_index()['state'],'blocked');self.assertEqual(fn.call_count,1)
  self.assertEqual(read(self.folder/'active.json')['model'],'old')
 def test_existing_build_is_not_duplicated(self):
  self.active();r.BUILD_LOCK.acquire()
  try:
   with patch.object(r,'build') as build:self.assertEqual(r.reconcile_index()['state'],'busy');build.assert_not_called()
  finally:r.BUILD_LOCK.release()
 def test_no_index_does_not_spend_on_first_start(self):
  with patch.object(r,'build') as build:self.assertEqual(r.reconcile_index()['state'],'not_started');build.assert_not_called()
 def test_dimension_switch_requires_new_index(self):
  self.active('new',3)
  with patch.object(r,'build',return_value={'model':'new','generation':'g'}) as build:self.assertEqual(r.reconcile_index()['state'],'completed');build.assert_called_once_with()
 def test_unfinished_attempt_is_not_blindly_repeated(self):
  self.active();key=r.fingerprint(['new',2,r.SLICE_VERSION]);write(self.folder/'auto-update.json',{'attempts':{key:{'state':'running'}}})
  with patch.object(r,'build') as build:self.assertEqual(r.reconcile_index()['state'],'blocked');build.assert_not_called()

if __name__=='__main__':unittest.main()
