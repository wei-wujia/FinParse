import copy
import json
import unittest
from unittest.mock import patch

import jsonschema
from pipeline.common import ROOT, read
from pipeline.model_guidance import guide, constrain_wire, constrain_patch


class SourceGuidanceContractTests(unittest.TestCase):
    def test_legacy_wrong_pledge_role_cannot_become_mandatory_model_evidence(self):
        from pipeline.model_guidance import source_groups
        from pipeline.evidence_audit import HARD_FAILURES
        candidate = {'events': [{'record_id': 'row', 'source_anchor': 'quantity',
                     'evidence': {'shareholder_role': {'block_ids': ['other-person-role']},
                                  'pledged_shares': {'block_ids': ['quantity', 'share-unit']}}}]}
        with patch('pipeline.rule_interface.extract', return_value=(candidate, {})), \
             patch('pipeline.evidence_audit.audit', return_value=[
                 {'record_id': 'row', 'field': 'shareholder_role', 'outcome': next(iter(HARD_FAILURES))}]):
            groups = source_groups({'document':{},'pages':[]}, 'pledge')
        self.assertNotIn('shareholder_role', groups[0]['fields'])
        self.assertEqual(groups[0]['fields']['pledged_shares'], ['quantity', 'share-unit'])

    def test_direct_denominator_synonyms_and_wrong_basis(self):
        from pipeline.field_proofs import binding_issues
        for source in ('占公司总股本的比例', '占公司股份总数的28.48%', '占上市公司股份总数比例'):
            doc = {'pages': [{'blocks': [{'block_id': 'source', 'text': source}]}]}
            event = {'record_id': 'event', 'ratio_denominator': '公司总股本',
                     'evidence': {'ratio_denominator': {'block_ids': ['source']}}}
            self.assertEqual(binding_issues({'events': [event]}, doc, 'equity'), [])
            event['ratio_denominator'] = '股东持股'
            self.assertEqual(len(binding_issues({'events': [event]}, doc, 'equity')), 1)

    def fixture(self):
        doc = {'model_location_registry': [
            {'anchor': 'trade-a', 'fields': {'subject_role': ['name-a', 'role-a'],
             'holding_before': ['name-a', 'before-header', 'share-unit', 'cell-a'],
             'holding_ratio_after': ['name-a', 'after-header', 'percent-unit', 'ratio-a']}},
            {'anchor': 'trade-b', 'fields': {'holding_before': ['name-b', 'before-header', 'share-unit', 'cell-b']}}]}
        aliases = {'R' + str(i): value for i, value in enumerate([
            'trade-a', 'trade-b', 'name-a', 'name-b', 'role-a', 'before-header', 'after-header',
            'share-unit', 'percent-unit', 'cell-a', 'cell-b', 'ratio-a'])}
        return doc, aliases

    def test_each_holding_and_role_chain_is_complete_in_both_request_interfaces(self):
        doc, aliases = self.fixture()
        rows = guide(doc, 'equity', aliases)['rows']
        self.assertEqual(set(rows[0]['complete_reference_bundles']),
                         {'subject_role', 'holding_before', 'holding_ratio_after'})
        wire = {'properties': {'events': {'items': {}}}}
        constrained = constrain_wire(wire, doc, 'equity', aliases)
        schema = constrained['properties']['events']['items']
        for field, refs in rows[0]['complete_reference_bundles'].items():
            good = {'transaction_anchor': rows[0]['anchor'], field: {'value': 12, 'refs': refs}}
            jsonschema.validate(good, schema)
            for source in refs:
                bad = copy.deepcopy(good); bad[field]['refs'].remove(source)
                with self.assertRaises(jsonschema.ValidationError):
                    jsonschema.validate(bad, schema)
        patch_wire = {'properties': {'field_updates': {'properties': {'event-a': {'properties':
            {f: {} for f in rows[0]['complete_reference_bundles']}}}}}}
        constrain_patch(patch_wire, doc, 'equity', aliases,
                        [{'record_id': 'event-a', 'transaction_anchor': 'trade-a'}],
                        [{'record_id': 'event-a', 'field_names': list(rows[0]['complete_reference_bundles'])}])
        for field in rows[0]['complete_reference_bundles']:
            schema = patch_wire['properties']['field_updates']['properties']['event-a']['properties'][field]
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate({'value': 12, 'evidence_refs': []}, schema)

    def test_same_number_in_other_subject_or_other_column_is_not_a_reference_chain(self):
        doc, aliases = self.fixture()
        rows = guide(doc, 'equity', aliases)['rows']
        schema = constrain_wire({'properties': {'events': {'items': {}}}}, doc, 'equity', aliases)['properties']['events']['items']
        for wrong in (rows[1]['complete_reference_bundles']['holding_before'],
                      rows[0]['complete_reference_bundles']['holding_ratio_after']):
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate({'transaction_anchor': rows[0]['anchor'], 'holding_before': {'value': 12, 'refs': wrong}}, schema)

    def test_focus_and_missing_cross_page_role_keep_boundaries(self):
        doc, aliases = self.fixture()
        partial = {k: v for k, v in aliases.items() if v != 'role-a'}
        row = guide(doc, 'equity', partial, {'trade-a'})['rows'][0]
        self.assertFalse(row['context_complete'])
        self.assertNotIn('subject_role', row['complete_reference_bundles'])
        self.assertEqual(row['missing_source_ids'], ['role-a'])
        self.assertEqual(len(guide(doc, 'equity', aliases, {'trade-a'})['rows']), 1)

    def test_pledge_preparation_uses_current_table_and_never_calls_transport(self):
        from pipeline.pledge_requests import prepare
        batch = read(ROOT / 'config/generalization-batch-v1621.json')['documents']
        for record in [r for r in batch if r['kind'] == 'pledge']:
            doc = read(ROOT / 'runs' / record['run'] / 'parsed.json'); before = copy.deepcopy(doc)
            with patch('pipeline.model_pool.CapabilityRouter.call', side_effect=AssertionError('No transport allowed')):
                current, requests = prepare(doc)
            self.assertEqual(doc, before)
            count = 0
            for request in requests:
                self.assertLessEqual(request['request_bytes'], 54000)
                data = json.loads(request['messages'][1]['content'])
                for row in data['model_source_locations']['rows']:
                    self.assertTrue(row['context_complete'])
                    self.assertTrue(set(row['complete_reference_bundles']) <= set(row['field_sources']))
                    count += 1
                field = request['wire']['properties']['events']['items']['properties']['is_extension']
                self.assertEqual(field['anyOf'][0]['properties']['value']['type'], 'null')
            self.assertEqual(count, len(current['table_structure']['transactions']))


if __name__ == '__main__':
    unittest.main()
