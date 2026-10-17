import unittest,copy
from unittest.mock import patch
from pipeline.gates_v166 import combine,structural_retry_needed
from pipeline.closure_v166 import equal,map_candidate,proof_valid
from pipeline.live_atomic_v1425 import audit,patch_request

def document():
 return {'pages':[{'page':1,'width':100,'height':100,'blocks':[{'block_id':'q','page':1,'bbox':[1,1,10,10],'block_type':'text_line','text':'甲本次增持1200股','source':'native'}]}]}
def event(i='e'):
 return {'record_id':i,'shares':1200,'subject_name':'甲','evidence':{'shares':{'block_ids':['q'],'quotes':['1200股'],'page':[1]}}}
class ClosureAndGates(unittest.TestCase):
 def test_zero_and_false_not_same(self):self.assertFalse(equal(0,False));self.assertTrue(equal(0,0));self.assertFalse(equal(None,0))
 def test_quote_must_really_exist(self):
  e=event();self.assertTrue(proof_valid(e,'shares',document()));e['evidence']['shares']['quotes']=['1201股'];self.assertFalse(proof_valid(e,'shares',document()))
 def test_duplicate_physical_rows_not_matched_by_value(self):
  c={'value':1200,'evidence':[{'block_id':'q'}]};out=map_candidate(c,'shares',[event('one'),event('two')],document(),[]);self.assertEqual('证据不足',out['status']);self.assertEqual(2,len(out['event_ids']))
 def test_missing_field_keeps_omission(self):
  e=event();e['shares']=None;out=map_candidate({'value':1200,'evidence':[{'block_id':'q'}]},'shares',[e],document(),[]);self.assertEqual('仍遗漏',out['status'])
 def test_business_issue_selects_exact_field(self):
  failure={'valid':False,'errors':[{'category':'business','path':'events[0].shares','reason':'累计持股不是当次股数','source_ids':['q']}],'warnings':[]}
  with patch('pipeline.gates_v166.business_check',return_value=failure):v=combine({'valid':True,'errors':[]},{'events':[event()]},document(),'equity')
  self.assertFalse(v['valid']);self.assertEqual('shares',v['issues'][0]['field']);self.assertEqual('e',v['issues'][0]['record_id']);self.assertEqual('business',v['issues'][0]['category'])
 def test_event_coverage_requires_structural_repair(self):
  with patch('pipeline.gates_v166.business_check',return_value={'errors':[{'path':'events','reason':'独立行漏掉','source_ids':['q']}]}):v=combine({'errors':[]},{'events':[]},document(),'equity')
  self.assertTrue(structural_retry_needed(v))
 def test_partial_piece_does_not_require_other_pieces(self):
  with patch('pipeline.gates_v166.business_check',return_value={'errors':[]}) as call:combine({'errors':[]},{'events':[event()]},document(),'equity',True)
  self.assertEqual([],call.call_args.kwargs['inventory'])
 def test_historical_audit_cannot_skip_new_gate(self):
  r={'part':1,'document':document(),'wire':{},'aliases':{},'focus_ids':['q']};p={'events':[event()]}
  failure={'valid':False,'errors':[{'path':'events[0].shares','reason':'单位错误','source_ids':['q']}],'warnings':[]}
  with patch('pipeline.live_atomic_v1425.expand',return_value=(p,[],None)),patch('pipeline.live_atomic_v1425.check',return_value={'valid':True,'errors':[]}),patch('pipeline.live_atomic_v1425.repair',return_value=(p,[])),patch('pipeline.gates_v166.business_check',return_value=failure):a=audit({'text':'{}'},r,document(),'equity')
  self.assertFalse(a['raw_validation']['valid']);self.assertFalse(a['reference_repaired_validation']['valid'])
 def test_coverage_repair_bounded_to_whole_part_once(self):
  p={'events':[event()]};a={'reference_repaired_payload':p,'reference_repaired_validation':{'errors':['events: 独立源交易行遗漏'],'issues':[{'code':'source_row_coverage'}]}}
  r={'messages':[{'role':'user','content':'仅原文'}],'response_format':{},'wire':{},'aliases':{}}
  req=patch_request(a,r,document(),'equity');self.assertEqual('structure_once',req['mode']);self.assertEqual(2,len(req['messages']));self.assertEqual('仅原文',req['messages'][0]['content'])
 def test_nonempty_different_value_not_called_missing(self):
  e=event();e['shares']=1201;r=map_candidate({'value':1200,'evidence':[{'block_id':'q'}]},'shares',[e],document(),[]);self.assertEqual('证据不足',r['status'])
 def test_missing_entire_row_inside_grid_detected(self):
  from pipeline.reliability_v165 import grid_issues
  cs=[{'block_id':'a','bbox':[0,0,10,10],'text':'1'},{'block_id':'b','bbox':[0,20,10,30],'text':'3'}]
  self.assertEqual('lost_table_row_or_cell',grid_issues([{'bbox':[1,12,9,18],'text':'2'}],cs)[0]['code'])
 def test_number_in_wrong_column_detected(self):
  from pipeline.reliability_v165 import grid_issues
  self.assertEqual('cell_line_disagreement',grid_issues([{'bbox':[1,1,9,9],'text':'1200'}],[{'block_id':'a','bbox':[0,0,10,10],'text':'2400'}])[0]['code'])
 def test_body_number_outside_table_not_false_failure(self):
  from pipeline.reliability_v165 import grid_issues
  self.assertEqual([],grid_issues([{'bbox':[1,31,9,40],'text':'2026'}],[{'block_id':'a','bbox':[0,0,10,10],'text':'2400'}]))
 def test_supplementary_no_conflicts_with_same_row_purpose(self):
  from pipeline.business_gate_v165 import check
  e={'record_id':'p','event_type':'新增质押','event_status':'已发生','shareholder_name':'甲','is_supplementary_pledge':False,'pledge_purpose':'重新进行质押登记并补充质押','evidence':{}}
  r=check({'events':[e]},document(),'pledge',[]);self.assertTrue(any('冲突' in x['reason'] for x in r['errors']))
 def test_mixed_old_and_structured_errors_kept(self):
  from pipeline.gates_v166 import categorized_errors
  es=categorized_errors({'errors':['证据错误',{'category':'business','path':'e.shares','reason':'不能差额推算'},'模型连接失败或超时']})
  self.assertEqual(['evidence','business','transport'],[e['category'] for e in es]);self.assertEqual('e.shares',es[1]['path'])
 def test_investment_not_award_amount(self):
  from pipeline.business_gate_v165 import check
  d=document();d['pages'][0]['blocks'][0]['text']='3、项目总投资：约97004.39万元'
  e={'record_id':'p','event_type':'正式中标','event_status':'已中标','winning_entity':'甲','amount':970043900,'evidence':{'amount':{'block_ids':['q']}}}
  self.assertTrue(any('投资规模' in x['reason'] for x in check({'events':[e]},d,'bid',[])['errors']))
 def test_amount_scope_does_not_enable_announcement_scope_repair(self):
  from pipeline.type_specs import fields
  p={'events':[{'record_id':'e',**{f:None for f in fields('bid')}}]}
  a={'reference_repaired_payload':p,'reference_repaired_validation':{'errors':['e/amount_scope: 投资口径错误'],'issues':[]},'source_trace':[]}
  r={'wire':{'properties':{'scope_label':{'type':'string','enum':['目标公告']},'scope_basis':{'type':'object','properties':{'source_refs':{'type':'array'}}}}},'document':document()}
  with patch('pipeline.live_atomic_v1425.old_patch',return_value=([{'content':''},{'content':'{}'}],{'type':'object','properties':{}},{})),patch('pipeline.live_atomic_v1425.source_contract',return_value={}):req=patch_request(a,r,document(),'bid')
  self.assertEqual({'type':'null'},req['wire']['properties']['scope_update'])
 def test_borderless_multiple_columns_not_inside_detected_grid(self):
  from pipeline.reliability_v165 import grid_issues
  cells=[{'block_id':'a','bbox':[0,0,10,10],'text':'1200'}]
  lines=[{'bbox':[15,1,24,9],'text':'2400'},{'bbox':[30,1,39,9],'text':'3.88'}]
  self.assertEqual(2,len([x for x in grid_issues(lines,cells) if x['code']=='uncovered_numeric_columns']))
 def test_adjacent_boolean_not_allowed_inside_numeric_cell(self):
  from pipeline.reliability_v165 import grid_issues
  self.assertEqual('merged_number_and_boolean',grid_issues([{'bbox':[1,1,9,9],'text':'3480'}],[{'block_id':'a','bbox':[0,0,10,10],'text':'3,480是'}])[0]['code'])
 def test_dropped_entire_table_not_hidden_by_other_table(self):
  from pipeline.reliability_v165 import unrecovered_text_tables
  lines=[{'block_id':str(i),'text':t,'bbox':[i*20,0,i*20+15,10]} for i,t in enumerate(['股东姓名','股数','比例'])]
  lines += [{'text':'1200','bbox':[20,20,35,30]},{'text':'2.5','bbox':[40,20,55,30]}]
  cells=[{'bbox':[0,100,60,150],'text':'另一个已恢复表格'}]
  self.assertEqual('unrecovered_borderless_table',unrecovered_text_tables(lines,cells)[0]['code'])
 def test_complete_table_not_flagged_by_header_detector(self):
  from pipeline.reliability_v165 import unrecovered_text_tables
  lines=[{'block_id':str(i),'text':t,'bbox':[i*20,0,i*20+15,10]} for i,t in enumerate(['股东姓名','股数','比例'])]
  lines += [{'text':'1200','bbox':[20,20,35,30]},{'text':'2.5','bbox':[40,20,55,30]}]
  self.assertEqual([],unrecovered_text_tables(lines,[{'bbox':[0,0,60,40],'text':'已恢复'}]))
 def test_body_numeric_paragraph_not_borderless_table(self):
  from pipeline.reliability_v165 import unrecovered_text_tables
  self.assertEqual([],unrecovered_text_tables([{'text':'2026','bbox':[0,0,20,10]},{'text':'1200','bbox':[0,20,20,30]}],[]))
if __name__=='__main__':unittest.main()
