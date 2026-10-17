import copy,unittest
from pipeline.field_proofs_v1611 import currency_proof,plan_holding_candidates,listed_role_proofs

def block(i,text,y=30,col=None,row=None,x=0):
    b={'block_id':i,'text':text,'page':1,'bbox':[x,y,x+95,y+15],'block_type':'text_line'}
    if col is not None:b.update(block_type='table_cell',column=col,row=row,table_index=1)
    return b
def doc(bs):return {'pages':[{'page':1,'width':600,'height':800,'blocks':bs,'text':'\n'.join(b['text'] for b in bs)}]}

class FieldProofs1611(unittest.TestCase):
    def plan(self):
        bs=[block('context','1.本次计划增持主体及持股情况',10),block('nameh','姓名',40,1,1),
            block('qh','持股数量（股）',40,2,1,100),block('rh','占总股本比例（%）',40,3,1,200),
            block('name','张三',60,1,2),block('q','12,300',60,2,2,100),block('r','0.05%',60,3,2,200)]
        e={'subject_name':'张三','event_type':'增持','event_status':'拟发生','holding_before':12300,'holding_ratio_before':.0005}
        return doc(bs),e
    def test_capital_currency_cannot_transfer_to_contract(self):
        d=doc([block('a','本次合同金额100元'),block('c','注册资本：1000万元人民币')]);e={'evidence':{'currency':{'block_ids':['a','c']}}}
        self.assertFalse(currency_proof(e,d)['valid'])
    def test_explicit_transaction_currency_accepted(self):
        d=doc([block('a','本次合同金额人民币100元')]);e={'evidence':{'currency':{'block_ids':['a']}}};self.assertTrue(currency_proof(e,d)['valid'])
    def test_unit_definition_accepted(self):
        d=doc([block('a','元 指 人民币元')]);e={'evidence':{'currency':{'block_ids':['a']}}};self.assertTrue(currency_proof(e,d)['valid'])
    def test_plan_start_hold_is_direct_not_calculated(self):
        d,e=self.plan();p=plan_holding_candidates(e,'holding_before',d);self.assertEqual(1,len(p));self.assertEqual('q',p[0]['cell']['block_id'])
    def test_plan_ratio_uses_direct_percent_once(self):
        d,e=self.plan();self.assertEqual(1,len(plan_holding_candidates(e,'holding_ratio_before',d)))
    def test_actual_trade_cannot_use_plan_start_exception(self):
        d,e=self.plan();e['event_status']='已完成';self.assertFalse(plan_holding_candidates(e,'holding_before',d))
    def test_plan_start_not_after_holding(self):
        d,e=self.plan();e['holding_after']=12300;self.assertFalse(plan_holding_candidates(e,'holding_after',d))
    def test_wrong_subject_or_value_rejected(self):
        d,e=self.plan();e['subject_name']='李四';self.assertFalse(plan_holding_candidates(e,'holding_before',d));e['subject_name']='张三';e['holding_before']=12301;self.assertFalse(plan_holding_candidates(e,'holding_before',d))
    def test_missing_context_or_unit_rejected(self):
        d,e=self.plan();d['pages'][0]['blocks'][0]['text']='股东名单';self.assertFalse(plan_holding_candidates(e,'holding_before',d));d,e=self.plan();d['pages'][0]['blocks'][2]['text']='持股数量';self.assertFalse(plan_holding_candidates(e,'holding_before',d))
    def test_shared_role_list_not_missing_later_names(self):
        d=doc([block('a','高级管理人员张三、李四、王五保证本次披露真实。')]);self.assertEqual('高级管理人员',listed_role_proofs('王五',d)[0]['value'])
    def test_role_change_does_not_leak(self):
        d=doc([block('a','高级管理人员张三，股东李四保证本次披露真实。')]);self.assertFalse(listed_role_proofs('李四',d))
    def test_compound_prefix_preserves_role_priority(self):
        d=doc([block('a','董事、高级管理人员张三、高级管理人员李四、王五保证本次披露真实。')]);self.assertEqual('董事',listed_role_proofs('张三',d)[0]['value']);self.assertEqual('高级管理人员',listed_role_proofs('王五',d)[0]['value'])
    def test_negative_role_is_rejected(self):
        d=doc([block('a','原高级管理人员张三、李四已离任。')]);self.assertFalse(listed_role_proofs('李四',d))
    def test_duplicate_proofs_are_not_duplicate_rows(self):
        from unittest.mock import patch
        from pipeline.equity_sources_v1420 import candidates
        p={'value':123,'refs':[block('same','123')],'relation':'path_one'}
        with patch('pipeline.equity_sources_v1420.table_candidates',return_value=[p]),patch('pipeline.equity_sources_v1420.prose_candidates',return_value=[]),patch('pipeline.source_completion_v167.explicit_candidates',return_value=[]),patch('pipeline.source_completion_v167.form_candidates',return_value=[]),patch('pipeline.business_sources_v1610.trade_candidates',return_value=[copy.deepcopy(p)]):
            self.assertEqual(1,len(candidates({'subject_name':'张三'},'shares',{'pages':[]})))
    def test_equal_values_on_distinct_rows_remain_distinct(self):
        from unittest.mock import patch
        from pipeline.equity_sources_v1420 import candidates
        a={'value':123,'refs':[block('row_one','123')]};b={'value':123,'refs':[block('row_two','123')]}
        with patch('pipeline.equity_sources_v1420.table_candidates',return_value=[a,b]),patch('pipeline.equity_sources_v1420.prose_candidates',return_value=[]),patch('pipeline.source_completion_v167.explicit_candidates',return_value=[]),patch('pipeline.source_completion_v167.form_candidates',return_value=[]),patch('pipeline.business_sources_v1610.trade_candidates',return_value=[]):
            self.assertEqual(2,len(candidates({'subject_name':'张三'},'shares',{'pages':[]})))

if __name__=='__main__':unittest.main()
