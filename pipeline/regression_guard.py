"""Read-only regression entry for source-chain and stable-interface contracts."""
import json
import unittest
from unittest.mock import patch
from .common import ROOT
from .dependencies import validate
from .evidence_followup import records
from .report_catalog import profile, report_path


def run():
    declaration=validate(ROOT)
    report=json.loads(report_path(ROOT,'business_evidence').read_text(encoding='utf-8-sig'))
    pending=records(ROOT)
    if len(pending)!=report.get('pending_count'):
        raise AssertionError('Pending evidence report failed its source/hash/boundary validation')
    if any(r.get('accepted_as_field_evidence') or r.get('decision')!='retain_pending' for r in pending.values()):
        raise AssertionError('Supplemental investigation cannot release a pending business case')
    suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(name) for name in
                             ('tests.test_complete_chains','tests.test_generalization_contract','tests.test_training_recovery','tests.test_replay_cache_contract'))
    with patch('pipeline.model_pool.CapabilityRouter.call',side_effect=AssertionError('Regression guard cannot infer')):
        result=unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():raise AssertionError('Source chain or interface regression')
    return {'version':profile(ROOT)['version'],'passed':True,'tests':result.testsRun,
            'dependencies':declaration,'pending_cases':len(pending),'new_API_calls':0,
            'independent_extraction_quality':'未评测'}


if __name__=='__main__':print(json.dumps(run(),ensure_ascii=False))
