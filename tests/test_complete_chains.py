import copy
import importlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import jsonschema
from pipeline.common import ROOT, read, write
from pipeline.live_extraction import prepare, patch_request
from pipeline.model_guidance import constrain_wire, guide
from pipeline.atomic_protocol import expand
from pipeline.model_protocol import check
from pipeline.report_catalog import profile, report_path


class CompleteChainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder=ROOT/'runs/2026-10-13T125448450088+0000-9de7c639'
        cls.doc=read(cls.folder/'parsed.json')
        cls.model=read(cls.folder/'model.json')
        cls.d,cls.requests=prepare(cls.doc,'equity')
        cls.r=cls.requests[0]
        cls.a=cls.model['part_audits'][0]

    def atomic(self):
        p=copy.deepcopy(self.a['raw_payload']);rev={v:k for k,v in self.r['aliases'].items()}
        from pipeline.type_specs import fields
        for e,t in zip(p['events'],self.a['raw_source_trace']):
            evidence=e.pop('evidence');reasons=e.pop('null_reasons')
            for f in fields('equity'):
                e[f]={'value':e[f],'null_reason':reasons[f],
                      'refs':[rev[i] for i in evidence[f]['block_ids']]}
            e['transaction_anchor']=rev[t['transaction_anchor']]
        basis=copy.deepcopy(self.a['scope_basis']);basis['source_refs']=[rev[i] for i in basis.pop('source_ids')]
        p['scope_basis']=basis
        return p

    def completed(self):
        p=self.atomic()
        row=json.loads(self.r['messages'][1]['content'])['model_source_locations']['rows'][0]
        for f,ids in row['complete_reference_bundles'].items():
            p['events'][0][f]['refs']=list(dict.fromkeys(p['events'][0][f]['refs']+ids))
        return p

    def test_old_number_only_citations_are_rejected_before_expand(self):
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(self.atomic(),self.r['wire'])

    def test_complete_chain_expands_and_preserves_values(self):
        p,trace,basis=expand(self.completed(),self.r['document'],'equity',self.r['wire'],self.r['aliases'])
        self.assertTrue(check(p,self.d,'equity',trace,basis)['valid'])
        for f in ('shares','change_ratio','ratio_denominator'):
            self.assertEqual(p['events'][0][f],self.a['raw_payload']['events'][0][f])

    def test_omitting_any_required_subject_or_transaction_span_rejected(self):
        row=json.loads(self.r['messages'][1]['content'])['model_source_locations']['rows'][0]
        for field,ids in row['complete_reference_bundles'].items():
            for source in ids:
                with self.subTest(field=field,source=source):
                    p=self.completed();p['events'][0][field]['refs'].remove(source)
                    with self.assertRaises(jsonschema.ValidationError):jsonschema.validate(p,self.r['wire'])

    def test_equal_number_does_not_authorize_other_subject(self):
        p,trace,basis=expand(self.completed(),self.r['document'],'equity',self.r['wire'],self.r['aliases'])
        p['events'][0]['subject_name']='乙方集团有限公司'
        self.assertFalse(check(p,self.d,'equity',trace,basis)['valid'])

    def test_historical_plan_cannot_replace_actual_context(self):
        p=self.completed();p['events'][0]['shares']['refs']=['B0026','B0027','B0028']
        with self.assertRaises(jsonschema.ValidationError):jsonschema.validate(p,self.r['wire'])

    def test_missing_cross_page_context_is_not_claimed_complete(self):
        aliases={k:v for k,v in self.r['aliases'].items() if v!='p1_line_9'}
        rows=guide(self.d,'equity',aliases)['rows']
        self.assertFalse(rows[0]['context_complete'])
        self.assertNotIn('shares',rows[0]['complete_reference_bundles'])

    def test_renamed_and_reordered_aliases_are_not_hardcoded(self):
        aliases={'SOURCE-'+str(i):v for i,v in enumerate(reversed(list(self.r['aliases'].values())))}
        g=guide(self.d,'equity',aliases)
        self.assertTrue(all(i.startswith('SOURCE-') for ids in g['rows'][0]['complete_reference_bundles'].values() for i in ids))

    def test_wire_construction_does_not_mutate_input(self):
        old=copy.deepcopy(self.r['wire']);constrain_wire(old,self.d,'equity',self.r['aliases'])
        self.assertEqual(old,self.r['wire'])

    def test_limited_repair_uses_same_required_chain(self):
        request=patch_request(self.a,self.r,self.d,'equity')
        fields=request['wire']['properties']['field_updates']['properties']['EVT-0001']['properties']
        self.assertTrue(fields['shares']['allOf'])
        self.assertTrue(fields['change_ratio']['allOf'])

    def test_zero_event_cannot_hide_mixed_award_stage(self):
        from pipeline.rule_interface import check as gate
        from pipeline.state_projection import current
        for row in current(ROOT)['pending_stress']:
            doc=read(ROOT/'runs'/row['run_id']/'parsed.json')
            for payload in ({'scope_label':'目标公告','events':[]},{'scope_label':'相关但非目标公告','events':[]}):
                self.assertFalse(gate(payload,doc,row['doc_type'])['valid'])


class StableInterfaceTests(unittest.TestCase):
    def test_compatibility_modules_are_same_objects_and_patchable(self):
        for old,new in [('business_sources_v1610','source_business'),('protocol_v1425','model_protocol'),('atomic_protocol_v1425','atomic_protocol'),('live_atomic_v1425','live_extraction'),('source_cache_v1610','source_cache')]:
            a=importlib.import_module('pipeline.'+old);b=importlib.import_module('pipeline.'+new)
            self.assertIs(a,b)
            with patch.object(a,'compatibility_probe',42,create=True):self.assertEqual(b.compatibility_probe,42)

    def test_source_helpers_have_one_implementation(self):
        from pipeline import source_text,source_business,semantic_sources,source_disclosures
        for provider in (source_business,semantic_sources,source_disclosures):
            self.assertIs(provider.norm,source_text.norm);self.assertIs(provider.unique,source_text.unique)

    def test_report_role_follows_configuration(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);cfg=profile();cfg['reports']['business_evidence']='reports/renamed-evidence.json'
            write(root/'config/release-profile.json',cfg)
            self.assertEqual(report_path(root,'business_evidence'),(root/'reports/renamed-evidence.json').resolve())

    def test_report_paths_cannot_escape_or_point_to_run_data(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for relative in ('../outside.json','reports/../../outside.json','runs/run.json','C:/outside.json'):
                cfg=profile();cfg['reports']['business_evidence']=relative;write(root/'config/release-profile.json',cfg)
                with self.assertRaises(ValueError):profile(root)

    def test_duplicate_cohort_keys_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);cfg=profile();cfg['groups'].append(cfg['groups'][0]);write(root/'config/release-profile.json',cfg)
            with self.assertRaises(ValueError):profile(root)

    def test_historical_role_paths_are_also_restricted(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);cfg=profile();cfg['legacy_groups']=[['old','../outside.json']]
            write(root/'config/release-profile.json',cfg)
            with self.assertRaises(ValueError):profile(root)

    def test_dependency_guard_rejects_return_to_version_alias(self):
        from pipeline.dependencies import validate
        with patch('pipeline.dependencies.dependency_graph',return_value={'compatibility_aliases':['pipeline.protocol_v1425']}):
            with self.assertRaises(AssertionError):validate(ROOT)


if __name__=='__main__':unittest.main()
