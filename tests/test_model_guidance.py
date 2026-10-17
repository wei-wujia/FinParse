import copy
import json
import unittest
import jsonschema
from unittest.mock import patch
from pipeline.common import ROOT, read
from pipeline.model_guidance import guide, selected_fields, attach
from pipeline.live_atomic_v1425 import prepare, patch_request


class GuidanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = read(ROOT/'reports/complex-training-live-v1616.json')['runs']

    def test_current_six_guides_are_source_only_and_inside_alias_budget(self):
        for row in self.runs:
            doc = read(ROOT/'runs'/row['run_id']/'parsed.json')
            prior = copy.deepcopy(doc)
            d, requests = prepare(doc, row['doc_type'])
            self.assertEqual(doc, prior)
            count = 0
            for r in requests:
                g = json.loads(r['messages'][1]['content'])['model_source_locations']
                self.assertFalse(g['uses_AI_annotations'])
                self.assertFalse(g['contains_normalized_answers'])
                self.assertLess(len(json.dumps(r['messages'],ensure_ascii=False).encode()),54000)
                for item in g['rows']:
                    self.assertIn(item['anchor'], r['aliases'])
                    self.assertNotIn('subject', item)
                    self.assertNotIn('value', item)
                    for ids in item['field_sources'].values():
                        self.assertTrue(set(ids) <= set(r['aliases']))
                    count += 1
            self.assertEqual(count, row['event_count'])

    def test_explicit_HKD_has_sources_bare_yuan_does_not(self):
        for row in self.runs:
            if row['doc_type'] != 'bid': continue
            _, rs = prepare(read(ROOT/'runs'/row['run_id']/'parsed.json'),'bid')
            groups = json.loads(rs[0]['messages'][1]['content'])['model_source_locations']['rows']
            if row['announcement_id']=='1225570531': self.assertTrue(groups[0]['currency_sources'])
            else: self.assertTrue(all(not g['currency_sources'] for g in groups))

    def test_physical_anchors_do_not_merge_equal_or_repeated_rows(self):
        doc={'model_location_registry':[{'anchor':'x','fields':{'amount':['a']}},{'anchor':'y','fields':{'amount':['a']}}]}
        g=guide(doc,'bid',{'B1':'x','B2':'y','B3':'a'})
        self.assertEqual(len(g['rows']),2)
        self.assertNotEqual(g['rows'][0]['anchor'],g['rows'][1]['anchor'])

    def test_focus_does_not_emit_context_event_or_unknown_reference(self):
        doc={'model_location_registry':[{'anchor':'x','fields':{'shares':['a','missing']}},{'anchor':'y','fields':{'shares':['b']}}]}
        g=guide(doc,'equity',{'B1':'x','B2':'y','B3':'a'}, {'x'})
        self.assertEqual(len(g['rows']),1)
        self.assertFalse(g['rows'][0]['context_complete'])
        self.assertEqual(g['rows'][0]['field_sources']['shares'],['B3'])

    def test_attachment_does_not_mutate_messages_or_values(self):
        messages=[{'role':'system','content':'source only'},{'role':'user','content':'{"blocks":[]}'}]
        before=copy.deepcopy(messages)
        out=attach(messages,{'model_location_registry':[]},'equity',{})
        self.assertEqual(messages,before)
        self.assertIn('回购主体',out[0]['content'])

    def test_currency_null_first_does_not_change_valid_values(self):
        from pipeline.atomic_protocol_v1425 import to_atomic
        from pipeline.protocol_v1425 import build
        row=self.runs[2]
        doc=read(ROOT/'runs'/row['run_id']/'parsed.json')
        messages,wire,alias=build(doc,'bid')
        currency=to_atomic(wire,'bid')['properties']['events']['items']['properties']['currency']
        self.assertEqual(currency['anyOf'][0]['properties']['value']['type'],'null')
        currency={'$defs':wire['$defs'],**currency}
        examples=[{'value':None,'null_reason':'原文未明确披露交易币种','refs':[]},
                  {'value':'HKD','null_reason':None,'refs':[next(iter(alias))]},
                  {'value':'CNY','null_reason':None,'refs':[next(iter(alias))]}]
        for value in examples:jsonschema.Draft202012Validator(currency).validate(value)

    def test_currency_examples_are_synthetic_and_not_announcement_answers(self):
        from pipeline.model_guidance import CURRENCY_EXAMPLES
        self.assertIn('虚构',CURRENCY_EXAMPLES)
        for row in self.runs:self.assertNotIn(row['announcement_id'],CURRENCY_EXAMPLES)

    def payload(self):
        return {'events':[{'record_id':'alpha'},{'record_id':'beta'}]}

    def test_structured_path_selects_only_own_event(self):
        out=selected_fields(self.payload(),{'errors':[{'path':'events[1].currency','reason':'币种缺口'}]},'equity')
        self.assertEqual([(x['record_id'],x['field_names']) for x in out],[('beta',['currency'])])

    def test_legacy_and_structured_paths_converge(self):
        a=selected_fields(self.payload(),{'errors':['alpha/shares: 引用不足']},'equity')
        b=selected_fields(self.payload(),{'issues':[{'path':'events[0].shares','reason':'引用不足'}]},'equity')
        self.assertEqual(a[0]['field_names'],b[0]['field_names'])

    def test_dot_path_in_message_and_nested_evidence_path(self):
        out=selected_fields(self.payload(),{'errors':['events[0].currency: 不应推定'],'issues':[{'path':'events[1].shares.evidence','reason':'缺少姓名'}]},'equity')
        self.assertEqual([(x['record_id'],x['field_names']) for x in out],[('alpha',['currency']),('beta',['shares'])])

    def test_unknown_event_field_and_incidental_field_word_do_not_leak(self):
        out=selected_fields(self.payload(),{'errors':['其他公告的shares不足',{'path':'events[90].currency'},{'path':'events[0].not_a_field'},{'record_id':'unknown','field':'shares'}]},'equity')
        self.assertEqual(out,[])

    def test_current_limited_repairs_receive_own_source_guide(self):
        for row in self.runs:
            if row['announcement_id'] not in ('1219067412','1224934286','1225390462'):continue
            d,rs=prepare(read(ROOT/'runs'/row['run_id']/'parsed.json'),row['doc_type'])
            a=read(ROOT/'runs'/row['run_id']/'model.json')['part_audits'][0]
            request=patch_request(a,rs[0],d,row['doc_type'])
            self.assertEqual(request['mode'],'limited_fields_once')
            self.assertTrue(json.loads(request['messages'][1]['content'])['model_source_locations']['rows'])


if __name__=='__main__':unittest.main()
