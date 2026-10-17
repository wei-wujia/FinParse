"""Cache invalidation and stage proof consistency; no production submissions."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pipeline.common import ROOT, read
from pipeline import verified_files


class VerifiedCacheTests(unittest.TestCase):
    def test_unchanged_file_reuses_verified_content(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'source.json';path.write_text('{"value":1}')
            digest = verified_files.sha(path)
            value = verified_files.read(path)
            with patch.object(Path, 'open', side_effect=AssertionError('unchanged content reopened')):
                self.assertEqual(verified_files.sha(path), digest)
                self.assertEqual(verified_files.read(path), value)

    def test_same_size_atomic_replacement_invalidates_even_with_restored_mtime(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'source.json';path.write_text('{"value":1}')
            old = verified_files.sha(path);verified_files.read(path);stat = path.stat()
            other = path.with_suffix('.new');other.write_text('{"value":2}')
            os.utime(other, ns=(stat.st_atime_ns, stat.st_mtime_ns));os.replace(other, path)
            self.assertNotEqual(verified_files.sha(path), old)
            self.assertEqual(verified_files.read(path)['value'], 2)

    def test_edit_and_delete_do_not_return_stale_values(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'source.json';path.write_text('{"value":1}')
            old = verified_files.sha(path);verified_files.read(path)
            path.write_text('{"value":123}')
            self.assertNotEqual(verified_files.sha(path), old)
            self.assertEqual(verified_files.read(path)['value'], 123)
            path.unlink()
            for function in (verified_files.sha, verified_files.read):
                with self.assertRaises(FileNotFoundError):function(path)

    def test_cached_json_is_not_shared_mutable_state(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'source.json';path.write_text('{"items":[1]}')
            value = verified_files.read(path);value['items'].append(2)
            self.assertEqual(verified_files.read(path), {'items': [1]})


class ReplayStageTests(unittest.TestCase):
    def test_blank_text_cannot_break_cross_page_agreement_chain(self):
        from pipeline.rule_interface import validate_candidate
        row = next(r for r in read(ROOT/'reports/program-replay-runs.json')['documents'] if r['announcement_id']=='1225361481')
        folder=ROOT/'runs'/row['run_id'];result=read(folder/'result.json');doc=read(folder/'parsed.json')
        doc['pages'][0]['blocks'].append({'block_id':'blank-separator','page':1,'text':'  ','bbox':[1,1,2,2],'block_type':'text'})
        self.assertTrue(validate_candidate(result['stages']['final']['payload'],doc,'equity',result['source_trace'])['valid'])

    def test_replay_rejects_traversal_before_loading(self):
        from pipeline.program_replay import replay
        for value in ('../outside', 'C:/outside', '..\\outside', 'x/y', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):replay(value)

    def test_explicit_source_anchor_survives_shared_stage_validation(self):
        from pipeline.stage_quality import audit_stages
        from pipeline.rule_interface import validate_candidate
        report = read(ROOT / 'reports/program-replay-runs.json')
        for aid in ('1225434080', '1225384323', '1225568376'):
            row = next(r for r in report['documents'] if r['announcement_id'] == aid)
            folder = ROOT / 'runs' / row['run_id']
            result, doc = read(folder / 'result.json'), read(folder / 'parsed.json')
            final = result['stages']['final']
            self.assertTrue(validate_candidate(final['payload'], doc, row['doc_type'], final['source_trace'])['valid'])
            only = audit_stages(result, doc, stage_names=('final',))['stages']['final']
            full = audit_stages(result, doc)['stages']['final']
            self.assertEqual(only['status'], 'passed')
            self.assertEqual(only, full)

    def test_pledge_partial_checks_do_not_require_other_chunks_but_whole_check_does(self):
        from pipeline.release_pledge import check
        from pipeline.candidate_validation import prepared
        from pipeline.evidence_links import resolve_row
        row = next(r for r in read(ROOT / 'reports/program-replay-runs.json')['documents'] if r['announcement_id'] == '1224887253')
        folder = ROOT / 'runs' / row['run_id'];result = read(folder / 'result.json')
        doc = prepared(read(folder / 'parsed.json'), 'pledge')
        payload = copy.deepcopy(result['stages']['final']['payload']);payload['events'] = payload['events'][:1]
        anchor = resolve_row(payload['events'][0], doc)['anchor']
        self.assertTrue(check(payload, doc, [anchor])['valid'])
        self.assertFalse(check(payload, doc)['valid'])
        other = next(r['anchor'] for r in doc['table_structure']['transactions'] if r['anchor'] != anchor)
        self.assertFalse(check(payload, doc, [other])['valid'])

    def test_hot_run_check_reuses_triage_without_reading_payload(self):
        from pipeline import quality_metrics as qm
        from pipeline.common import load_document
        row = read(ROOT / 'reports/program-replay-runs.json')['documents'][0]
        meta, _ = load_document(row['announcement_id'], True)
        meta = {**meta, 'doc_type': row['doc_type']}
        first = qm.check_run(ROOT, meta, row)
        self.assertTrue(first['checkable'])
        with patch('pipeline.failure_triage.build', side_effect=AssertionError('hot input classified twice')):
            second = qm.check_run(ROOT, meta, row)
        self.assertEqual(second['check_cache'], 'hash_cache')
        self.assertEqual(first['failure_triage'], second['failure_triage'])


if __name__ == '__main__':unittest.main()
