import copy,unittest
from pipeline.agreement_sources_v1612 import parties,views,transfer_tables,cited_role
from pipeline.equity_sources_v1420 import table_candidates,identity_names

def fixture():
    bs=[]
    def line(i,text,y):bs.append({'block_id':i,'text':text,'page':1,'block_type':'text_line','bbox':[10,y,590,y+12]})
    def cell(row,col,text,y1,y2=None,x2=None):
        bs.append({'block_id':f't1r{row}c{col}','text':text,'page':1,'block_type':'table_cell','row':row,'column':col,'table_index':1,'bbox':[(col-1)*90,y1,x2 or col*90,y2 or y1+20]})
    line('a','甲方1（转让方1）：甲测试有限公司',10);line('b','甲方2（转让方2）：乙测试有限公司',30)
    line('c','乙方（受让方）：丙测试有限公司',50);line('g','丙方1（担保方）：丁测试有限公司',70)
    for col,text in enumerate(('转让方','转让股份（股）','占公司总股本比例','受让方','受让股份（股）','占公司总股本比例'),1):cell(1,col,text,100)
    for row,name in ((2,'甲测试有限公司'),(3,'乙测试有限公司')):
        for col,text in ((1,name),(2,'100'),(3,'1%'),(5,'100'),(6,'1%')):cell(row,col,text,100+(row-1)*20)
    cell(2,4,'丙测试有限公司',120,160)
    for col,text in enumerate(('合计','200','2%','/','200','2%'),1):cell(4,col,text,160)
    line('d','权益变动时间为协议转让标的股份在登记结算公司办理股份过户登记手续完成之日；权益变动方式为协议转让。',210)
    line('p','标的股份每股转让价格为人民币2元，股份转让总价款合计为人民币400元，其中甲方1转让价款为200元，甲方2转让价款为200元。',240)
    return {'document':{'title':'股份转让报告书'},'pages':[{'page':1,'width':600,'height':800,'blocks':bs}]}

class AgreementSources1612(unittest.TestCase):
    def test_equal_shares_on_distinct_physical_rows_survive(self):
        v=views(fixture());send=[e for e in v if e['subject_role']=='转让方'];self.assertEqual(2,len(send));self.assertNotEqual(send[0]['source_anchor'],send[1]['source_anchor']);self.assertEqual(send[0]['shares'],send[1]['shares'])
    def test_sole_merged_recipient_uses_explicit_total(self):
        v=[e for e in views(fixture()) if e['subject_role']=='受让方'];self.assertEqual(1,len(v));self.assertEqual(200,v[0]['shares']);self.assertTrue(v[0]['source_anchor'].endswith('r4c5'))
    def test_guarantor_is_not_recipient(self):
        d=fixture();self.assertEqual(4,len(parties(d)));self.assertFalse(any(e['subject_name']=='丁测试有限公司' for e in views(d)))
    def test_no_total_means_no_implicit_sum(self):
        d=fixture();d['pages'][0]['blocks']=[b for b in d['pages'][0]['blocks'] if b.get('row')!=4];self.assertFalse(views(d))
    def test_inconsistent_total_rejected(self):
        d=fixture();next(b for b in d['pages'][0]['blocks'] if b['block_id']=='t1r4c5')['text']='201';self.assertFalse(views(d))
    def test_multiple_identical_tables_not_merged_by_value(self):
        d=fixture();dupes=copy.deepcopy([b for b in d['pages'][0]['blocks'] if b['block_type']=='table_cell'])
        for b in dupes:b['block_id']='copy-'+b['block_id'];b['table_index']=2
        d['pages'][0]['blocks']+=dupes;self.assertEqual(2,len(transfer_tables(d)));self.assertFalse(views(d))
    def test_numbered_role_requires_owner(self):
        d=fixture();e=views(d)[0];self.assertTrue(cited_role(e,d));e['evidence']['subject_role']['block_ids']=['b'];self.assertFalse(cited_role(e,d))
    def test_dates_remain_condition_and_null(self):
        for e in views(fixture()):self.assertEqual('条件日期',e['date_kind']);self.assertIsNone(e['date_start']);self.assertIsNone(e['date_end'])
    def test_completed_transfer_does_not_revert_to_conditional_plan(self):
        d=fixture();d['pages'][0]['blocks'].append({'block_id':'done','page':1,'block_type':'text_line','bbox':[10,270,590,282],'text':'本次权益变动涉及合计200股股份已于2026年1月2日完成过户登记。'})
        self.assertFalse(views(d))
    def test_recipient_holdings_not_inferred_from_transfer(self):
        e=next(e for e in views(fixture()) if e['subject_role']=='受让方');self.assertIsNone(e['holding_before']);self.assertIsNone(e['holding_after'])
    def test_amount_bound_to_numbered_party_not_distributed(self):
        v=views(fixture());self.assertTrue(all(e['amount']==200 for e in v if e['subject_role']=='转让方'));self.assertEqual(400,next(e['amount'] for e in v if e['subject_role']=='受让方'))
    def test_missing_price_does_not_compute_from_amount(self):
        d=fixture();next(b for b in d['pages'][0]['blocks'] if b['block_id']=='p')['text']='股份转让总价款合计为人民币400元。';self.assertTrue(all(e['price'] is None for e in views(d)))
    def test_ratio_evidence_contains_only_correct_numeric_column(self):
        d=fixture();bs={b['block_id']:b for b in d['pages'][0]['blocks']}
        for e in views(d):
            data=[bs[i] for i in e['evidence']['change_ratio']['block_ids'] if bs[i]['block_type']=='table_cell' and '%' in bs[i]['text']]
            self.assertEqual(1,len(data));self.assertIn(data[0]['column'],(3,6))
    def test_incomplete_receipt_cannot_be_marked_success_by_source_repair(self):
        from pipeline.response_replay_v1612 import replay
        from unittest.mock import patch
        m={'part_audits':[],'received_parts':0,'planned_parts':2,'transport_blocked':True}
        with patch('pipeline.response_replay_v1612.prepare_document',side_effect=lambda d,k:d),patch('pipeline.response_replay_v1612.check',return_value={'valid':False,'errors':['no_payload']}):
            r=replay(m,fixture(),'equity')
        self.assertEqual('quality_failed',r['status']);self.assertFalse(r['validation']['valid'])
    def test_scope_requires_named_subsidiary_collateral(self):
        from pipeline.scope_proofs_v1612 import subsidiary_pledge
        d=fixture();bs=d['pages'][0]['blocks'];bs.extend([{'block_id':'s'+str(i),'page':1,'block_type':'text_line','bbox':[10,300+i*20,590,312+i*20],'text':text} for i,text in enumerate(('关于质押全资子公司股权的公告','名称：子测试有限公司','公司持有子测试有限公司100%的股权，子测试有限公司为公司全资子公司。'))])
        self.assertEqual('相关但非目标公告',subsidiary_pledge(d)['scope_label']);bs[-1]['text']='公司持有子测试有限公司30%的股权。';self.assertIsNone(subsidiary_pledge(d))

if __name__=='__main__':unittest.main()
