"""Training-only source recovery, including rejected alternative bindings."""
import copy
import hashlib
import unittest
from unittest.mock import patch

from pipeline.common import ROOT, read, load_document
from pipeline.candidate_validation import prepared
from pipeline.rule_interface import validate_candidate
from pipeline.source_cache import session
from pipeline.source_reconstruction import reconstruct
from pipeline.source_text import blocks


class TrainingRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {}
        old = read(ROOT / 'reports/history/development-templates-v1626.json')
        with patch('pipeline.model_pool.CapabilityRouter.call', side_effect=AssertionError('Offline recovery cannot infer')):
            for row in old['documents']:
                if row['status'] == 'completed':
                    continue
                load_document(row['announcement_id'], training_only=True)
                path = ROOT / 'runs' / row['run_id'] / 'parsed.json'
                before = hashlib.sha256(path.read_bytes()).hexdigest()
                doc = read(path)
                with session():
                    current = prepared(doc, row['doc_type'])
                    payload, trace, changes = reconstruct(current, row['doc_type'])
                assert payload is not None, row['announcement_id']
                assert hashlib.sha256(path.read_bytes()).hexdigest() == before
                cls.cases[row['announcement_id']] = (current, payload, trace, changes)

    def case(self, aid):
        return self.cases[aid]

    def valid(self, aid, payload=None, trace=None):
        doc, base, original_trace, _ = self.case(aid)
        kind = 'pledge' if 'pledged_shares' in base['events'][0] else 'bid' if 'winning_entity' in base['events'][0] else 'equity'
        with session():
            return validate_candidate(payload or base, doc, kind, original_trace if trace is None else trace)

    def test_nine_sources_reconstruct_without_model_or_answer(self):
        self.assertEqual(len(self.cases), 9)
        for aid, (doc, payload, trace, changes) in self.cases.items():
            with self.subTest(aid=aid):
                self.assertTrue(self.valid(aid)['valid'])
                self.assertTrue(changes[0]['source_only'])
                self.assertEqual(len(trace), len(payload['events']))
                self.assertTrue(all(t['transaction_anchor'] in blocks(doc) for t in trace))

    def test_role_extraction_and_table_audit_use_same_proofs(self):
        for aid in ('1224887253', '1225403325'):
            doc, payload, _, _ = self.case(aid)
            by = {r['anchor']: r for r in doc['table_structure']['transactions']}
            for event in payload['events']:
                anchor = event['record_id'].removeprefix('source-')
                proofs = by[anchor]['candidates']['shareholder_role']
                self.assertEqual(event['shareholder_role'], proofs[0]['expected_value'])
                self.assertEqual(set(event['evidence']['shareholder_role']['block_ids']), set(proofs[0]['block_ids']))

    def test_cross_page_cumulative_uses_individual_not_aggregate(self):
        doc, payload, _, _ = self.case('1224912638')
        self.assertTrue(doc['table_structure']['links'])
        for event in payload['events']:
            self.assertEqual(event['cumulative_pledged_shares'], 8000000)
            self.assertAlmostEqual(event['cumulative_holding_ratio'], .0729)
            self.assertAlmostEqual(event['cumulative_total_capital_ratio'], .0078)
            self.assertIn('p2_table_1_row_1_cell_6', event['evidence']['cumulative_holding_ratio']['block_ids'])
        wrong = copy.deepcopy(payload)
        e = wrong['events'][0]
        field = 'cumulative_holding_ratio'
        e[field] = .0183  # disclosed aggregate, deliberately wrong denominator
        cell = blocks(doc)['p2_table_1_row_2_cell_6']
        from pipeline.multitype import set_field
        set_field(e, field, .0183, [cell, blocks(doc)['p1_table_3_row_1_cell_6']])
        self.assertFalse(self.valid('1224912638', wrong)['valid'])

    def test_cumulative_continuation_rejects_shifted_columns_or_new_section(self):
        from pipeline.table_graph import build
        doc = self.case('1224912638')[0]
        for variant in ('columns', 'section'):
            changed = copy.deepcopy(doc)
            if variant == 'columns':
                for b in changed['pages'][1]['blocks']:
                    if b['block_type'] == 'table_cell':
                        b['bbox'][0] += 25
                        b['bbox'][2] += 25
            else:
                changed['pages'][1]['blocks'].append({'block_id': 'new-section', 'page': 2,
                    'block_type': 'text', 'text': '二、其他事项', 'bbox': [45, 40, 300, 60]})
            _, graph = build(changed)
            self.assertFalse(graph['links'], variant)

    def test_punctuation_normalization_does_not_allow_other_pledgee(self):
        from pipeline.evidence_audit import value_supported
        self.assertTrue(value_supported('pledgee', '知识城(广州)融资租赁有限公司', '知识城（广州） 融资租赁有限 公司'))
        self.assertFalse(value_supported('pledgee', '知识城(深圳)融资租赁有限公司', '知识城（广州）融资租赁有限公司'))

    def test_single_focal_award_does_not_become_fee_component_events(self):
        _, payload, _, _ = self.case('1223056482')
        self.assertEqual(len(payload['events']), 1)
        self.assertIn('联合体', payload['events'][0]['winning_entity'])
        self.assertNotIn(payload['events'][0]['project_name'], ('工程建安费', '中标设计费'))
        wrong = copy.deepcopy(payload)
        wrong['events'][0]['winning_entity'] = '山东高速路桥集团股份有限公司'
        self.assertFalse(self.valid('1223056482', wrong)['valid'])

    def test_each_priced_package_keeps_own_physical_anchor(self):
        doc, payload, trace, _ = self.case('1221600871')
        self.assertEqual(len(payload['events']), 10)
        self.assertEqual(len({t['transaction_anchor'] for t in trace}), 10)
        wrong = copy.deepcopy(payload)
        from pipeline.multitype import set_field
        # Neighbouring paragraph quotes can include BOTH complete proofs.
        # This counterexample cites only the other package's physical cell.
        other = blocks(doc)[trace[1]['transaction_anchor']]
        set_field(wrong['events'][0], 'amount', wrong['events'][0]['amount'], [other])
        self.assertFalse(self.valid('1221600871', wrong)['valid'])

    def test_actual_date_evidence_excludes_later_plan_paragraph(self):
        _, payload, _, _ = self.case('1224970192')
        for e in payload['events']:
            self.assertEqual(e['date_start'], '2026-02-05')
            self.assertNotIn('计划', ''.join(e['evidence']['date_start']['quotes']))
        wrong = copy.deepcopy(payload)
        wrong['events'][0]['date_start'] = '2026-02-06'
        self.assertFalse(self.valid('1224970192', wrong)['valid'])

    def test_completed_transfer_does_not_allocate_aggregate_ratio_to_senders(self):
        _, payload, _, _ = self.case('1225568376')
        self.assertEqual(sorted(e['shares'] for e in payload['events']), [41180805, 41876431, 83057236])
        senders = [e for e in payload['events'] if e['subject_role'] == '转让方']
        self.assertTrue(all(e['change_ratio'] is None for e in senders))
        self.assertEqual(next(e['change_ratio'] for e in payload['events'] if e['subject_role'] == '受让方'), .2848)

    def test_plan_full_name_requires_definition_chain(self):
        _, payload, _, _ = self.case('1225110144')
        wrong = copy.deepcopy(payload)
        e = wrong['events'][0]
        e['evidence']['subject_name'] = {**e['evidence']['subject_name'], 'page': [2],
            'block_ids': ['p2_line_27'], 'quotes': [blocks(self.case('1225110144')[0])['p2_line_27']['text']]}
        self.assertFalse(self.valid('1225110144', wrong)['valid'])

    def test_duplicate_cannot_escape_by_changing_record_id_and_omitting_trace(self):
        for aid in self.cases:
            doc, payload, trace, _ = self.case(aid)
            wrong = copy.deepcopy(payload)
            event = copy.deepcopy(wrong['events'][0])
            event['record_id'] += '-copy'
            wrong['events'].append(event)
            self.assertFalse(self.valid(aid, wrong)['valid'], aid)

    def test_wrong_subject_and_missing_event_rejected_for_each_recovery(self):
        for aid in self.cases:
            doc, payload, trace, _ = self.case(aid)
            wrong = copy.deepcopy(payload)
            e = wrong['events'][0]
            field = 'shareholder_name' if 'pledged_shares' in e else 'winning_entity' if 'winning_entity' in e else 'subject_name'
            e[field] = '其他主体有限公司'
            self.assertFalse(self.valid(aid, wrong)['valid'], aid)
            missing = copy.deepcopy(payload)
            missing['events'].pop()
            self.assertFalse(self.valid(aid, missing)['valid'], aid)

    def test_same_paragraph_can_prove_different_products_or_dates(self):
        from pipeline.event_identity import source_identity
        _, payload, _, _ = self.case('1221600871')
        one = copy.deepcopy(payload['events'][0])
        two = copy.deepcopy(one)
        two['project_identifier'] = 'OTHER-PACKAGE'
        self.assertNotEqual(source_identity(one, 'bid'), source_identity(two, 'bid'))
        two = copy.deepcopy(one)
        two['record_id'] = 'new-id'
        self.assertEqual(source_identity(one, 'bid'), source_identity(two, 'bid'))
        two = copy.deepcopy(one)
        two['evidence']['amount']['block_ids'] = ['another-independent-physical-row']
        self.assertNotEqual(source_identity(one, 'bid'), source_identity(two, 'bid'))

    def test_semantic_products_on_shared_lines_survive_complete_validation(self):
        from pipeline.semantic_sources import clean_rows
        row = next(r for r in read(ROOT/'reports/complex-training-live-v1612.json')['runs'] if r['announcement_id']=='1225436925')
        doc = read(ROOT/'runs'/row['run_id']/'parsed.json')
        with session():
            current = prepared(doc, 'bid')
            payload, trace = clean_rows(current, 'bid')
            result = validate_candidate(payload, current, 'bid', trace)
        self.assertEqual(len(payload['events']), 4)
        self.assertEqual(len({t['transaction_anchor'] for t in trace}), 2)
        self.assertTrue(result['valid'], result['errors'])


if __name__ == '__main__':
    unittest.main()
