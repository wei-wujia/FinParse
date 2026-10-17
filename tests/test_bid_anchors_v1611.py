import copy,unittest
from pipeline.common import ROOT,read
from pipeline.bid_anchors_v1611 import bindings,unique_match,repair_trace,registry
from pipeline.multitype import validate

class BidAnchors1611(unittest.TestCase):
    def pair(self):
        d=read(ROOT/'history/1218215238/parsed.json')
        h=next(x for x in read(ROOT/'history/index.json')['documents'] if x['announcement_id']=='1218215238')
        e=copy.deepcopy(h['stages']['verified']['payload']['events'][0]);return d,e
    def test_same_priced_lot_has_one_physical_amount_anchor(self):
        d,e=self.pair();rows=bindings(d);self.assertEqual(1,len(rows));self.assertIsNotNone(rows[0]['canonical_anchor'])
        self.assertIsNotNone(unique_match(e,'p1_line_16',rows))
    def test_wrong_lot_does_not_match(self):
        d,e=self.pair();e['project_identifier']='OTHER';e['project_name']='其他项目';self.assertIsNone(unique_match(e,'p1_line_16',bindings(d)))
    def test_nearby_amount_not_selected(self):
        d,e=self.pair();e['amount']+=1;self.assertIsNone(unique_match(e,'p1_line_16',bindings(d)))
    def test_amount_reference_required(self):
        d,e=self.pair();e['evidence']['amount']['block_ids']=[];self.assertIsNone(unique_match(e,'p1_line_16',bindings(d)))
    def test_foreign_anchor_not_repaired(self):
        d,e=self.pair();t=[{'record_id':e['record_id'],'transaction_anchor':'p2_line_1'}];new,c=repair_trace({'events':[e]},t,d);self.assertEqual(t,new);self.assertFalse(c)
    def test_ambiguous_duplicate_rows_not_chosen(self):
        d,e=self.pair();rows=bindings(d);self.assertIsNone(unique_match(e,'p1_line_16',rows+copy.deepcopy(rows)))
    def test_trace_change_preserves_values_and_original(self):
        d,e=self.pair();p={'events':[e]};old=copy.deepcopy(p);t=[{'record_id':e['record_id'],'transaction_anchor':'p1_line_16'}];new,c=repair_trace(p,t,d)
        self.assertEqual(old,p);self.assertEqual('p1_line_16',t[0]['transaction_anchor']);self.assertTrue(c);self.assertTrue(c[0]['business_values_unchanged'])
    def test_ten_priced_groups_keep_ten_unique_anchors(self):
        d=read(ROOT/'history/1221600871/parsed.json');r=registry(d);self.assertEqual(10,len(r['views']));self.assertEqual(10,len({v['anchor'] for v in r['views']}))
    def test_null_currency_with_specific_reason_not_forced_to_CNY(self):
        d,e=self.pair();e['currency']=None;e['null_reasons']['currency']='原文只有元单位，未明确币种';e['evidence']['currency']={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'未披露'}
        v=validate({'scope_label':'目标公告','scope_reason':'原文披露中标','events':[e]},d,'bid')
        self.assertFalse(any('币种或口径' in x or '币种未披露' in x for x in v['errors']))

if __name__=='__main__':unittest.main()
