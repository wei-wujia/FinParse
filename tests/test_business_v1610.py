import copy,unittest
from unittest.mock import patch
from pipeline.business_sources_v1610 import role_proofs,actual_equity_rows,prose_equity
from pipeline.multitype_structure import temporal_at,meaning
from pipeline.equity_sources_v1420 import aliases
from pipeline.business_program_v1610 import apply
from pipeline.source_cache_v1610 import session
from pipeline.multitype import blank_event,set_field

def document(texts):
 return {'document':{'title':'增持完成公告'},'pages':[{'page':1,'width':600,'height':800,'blocks':[{'block_id':f'b{i}','page':1,'bbox':[10,10+i*30,580,30+i*30],'block_type':'text_line','text':t} for i,t in enumerate(texts)]}]}

class Business1610(unittest.TestCase):
 def test_multiple_literal_aliases(self):
  d=document(['盛甲（苏州）集团有限公司（以下简称“盛甲苏州”或“增持主体”）。'])
  self.assertEqual({'盛甲苏州','增持主体'},{a['short'] for a in aliases(d)})
  self.assertEqual({'盛甲(苏州)集团有限公司'},{a['full'] for a in aliases(d)})
 def test_unknown_alias_not_invented(self):self.assertEqual([],aliases(document(['盛甲苏州又称盛甲集团。'])))
 def test_legal_parentheses_not_silently_moved(self):
  self.assertEqual('盛甲(苏州)集团有限公司',aliases(document(['盛甲（苏州）集团有限公司（简称“甲方”）。']))[0]['full'])
 def test_percent_does_not_prove_role(self):self.assertEqual([],role_proofs('张甲',document(['张甲持股12%。'])))
 def test_other_subject_role_not_borrowed(self):self.assertEqual([],role_proofs('张乙',document(['控股股东张甲。'])))
 def test_negation_not_role(self):self.assertEqual([],role_proofs('张甲',document(['并非控股股东张甲。'])))
 def test_concert_party_not_controller(self):
  r=role_proofs('张乙',document(['控股股东张甲的一致行动人张乙。']))
  self.assertEqual('控股股东一致行动人',r[0]['value']);self.assertNotIn('控股股东',{x['value'] for x in r})
 def test_literal_controller(self):self.assertEqual('实际控制人',role_proofs('张甲',document(['实际控制人张甲。']))[0]['value'])
 def test_history_subheading(self):self.assertEqual('historical_trade',temporal_at(document(['一、信息披露义务人前六个月买卖股票的情况','买入100股']),1,50))
 def test_next_section_ends_history(self):self.assertEqual('current_or_unspecified',temporal_at(document(['一、前六个月买卖股票情况','二、本次权益变动','本次买入']),1,80))
 def test_toc_not_history(self):self.assertEqual('current_or_unspecified',temporal_at(document(['第六节 前六个月买卖股票情况........22','本次交易']),1,50))
 def test_historical_trade_is_not_current(self):
  from pipeline.quality_v1424 import current
  d=document(['一、前六个月买卖情况','本次增持数量']);self.assertFalse(current(d['pages'][0]['blocks'][1],d))
 def test_actual_header_variants(self):
  for text in ('本次增持公司股票数量（股）','减持股份数量(万股)','变动股数(股)'):self.assertEqual('quantity',meaning(text))
 def test_subject_header_variants(self):
  for text in ('姓名','信息披露义务人','交易主体'):self.assertEqual('subject',meaning(text))
 def test_holdings_not_trade_quantity(self):self.assertEqual('holding_after',meaning('增持后持有股份数量（股）'))
 def test_signing_preamble_does_not_make_receiver_sender(self):
  from source_relations import party_role
  d=document(['张甲、张乙与张丙签署协议，张甲、张乙将其合计持有公司100股转让给张丙。'])
  refs=d['pages'][0]['blocks'];e={'subject_name':'张丙','subject_role':'转让方'}
  self.assertFalse(party_role(e,refs,d));e['subject_role']='受让方';self.assertTrue(party_role(e,refs,d))
 def test_two_sender_roles_remain_independent(self):
  from source_relations import party_role
  d=document(['张甲、张乙将其合计持有公司100股转让给张丙。'])
  for name in ('张甲','张乙'):self.assertTrue(party_role({'subject_name':name,'subject_role':'转让方'},d['pages'][0]['blocks'],d))
 def test_9999_kind_is_invalid_not_determined(self):
  from pipeline.evidence_links import semantic_expected
  d=document(['9999年12月31日']);b=d['pages'][0]['blocks'][0]
  self.assertEqual('无效日期',semantic_expected('pledge_end_date_kind',{'data_ids':['b0']},{'b0':b}))
 def test_condition_is_preserved(self):
  from pipeline.evidence_links import semantic_expected
  d=document(['办理解除质押手续之日']);b=d['pages'][0]['blocks'][0]
  self.assertEqual('条件日期',semantic_expected('pledge_end_date_kind',{'data_ids':['b0']},{'b0':b}))
 def test_unknown_extension_not_false(self):
  from pipeline.evidence_links import semantic_expected,support
  d=document(['本次质押数量','100']);bs={b['block_id']:b for b in d['pages'][0]['blocks']};c={'block_ids':['b0','b1'],'data_ids':['b1'],'header_ids':['b0']}
  self.assertIsNone(semantic_expected('is_extension',c,bs));self.assertFalse(support('is_extension',False,c,bs))
 def test_explicit_no_extension(self):
  from pipeline.evidence_links import support
  d=document(['本次不涉及展期']);bs={b['block_id']:b for b in d['pages'][0]['blocks']}
  self.assertTrue(support('is_extension',False,{'block_ids':['b0'],'data_ids':[],'header_ids':[]},bs))
 def test_same_named_actual_prose(self):
  d=document(['盛甲集团有限公司（以下简称“盛甲”或“增持主体”）。','2026年1月1日至2026年1月2日期间，盛甲通过交易所以集中竞价交易方式合计增持公司股份100股，占公司总股本的0.2%，本次增持计划已实施完毕。'])
  with session():es=prose_equity(d)
  self.assertEqual(1,len(es));self.assertEqual(100,es[0]['shares']);self.assertEqual(.002,es[0]['change_ratio']);self.assertEqual('已完成',es[0]['event_status'])
 def test_plan_bound_not_actual_prose(self):
  d=document(['盛甲集团有限公司（以下简称“盛甲”）。','盛甲通过集中竞价交易方式合计增持公司股份不超过100股。']);self.assertEqual([],prose_equity(d))
 def test_cache_session_does_not_stale_across_operations(self):
  d=document(['甲甲产业有限公司（以下简称“甲甲”）。'])
  with session():self.assertEqual('甲甲',aliases(d)[0]['short'])
  d['pages'][0]['blocks'][0]['text']='乙乙产业有限公司（以下简称“乙乙”）。'
  with session():self.assertEqual('乙乙',aliases(d)[0]['short'])
 def test_program_does_not_mutate_raw(self):
  p={'events':[blank_event('equity','e')]};old=copy.deepcopy(p);apply(p,document(['没有交易']), 'equity');self.assertEqual(old,p)
 def test_focal_source_retains_one_anchor_and_original_graph(self):
  from pipeline.input_sources_v1423 import investment_history
  d=document(['2025年1月1日，甲联合体被确定为乙项目中标方。','项目投资不是新中标。']);d['multitype_structure']={'transactions':[{'anchor':'b1'}]}
  with patch('business_relations.investment_scope',return_value={'source_ids':['b0','b1']}):out=investment_history(d,'bid')
  self.assertEqual('b0',out['disclosed_focal_scope_v150']['anchor']);self.assertEqual(1,len(out['multitype_structure']['transactions']));self.assertEqual([{'anchor':'b1'}],d['multitype_structure']['transactions']);self.assertIn('source_graph_before_v1610',out)
 def test_focal_duplicate_award_clauses_not_guessed(self):
  from pipeline.input_sources_v1423 import investment_history
  d=document(['2025年1月1日，甲被确定为乙项目中标方。','2025年1月1日，丙被确定为丁项目中标方。'])
  with patch('business_relations.investment_scope',return_value={'source_ids':['b0','b1']}):out=investment_history(d,'bid')
  self.assertNotIn('anchor',out['disclosed_focal_scope_v150'])
 def table(self,quantity='100',same_column=False,span=1):
  d=document(['本次增持公告']);d['document']['title']='增持完成公告'
  rows=[('nh','姓名',1,1,[10,100,100,120]),('qh','本次增持公司股票数量(股)',1,1 if same_column else 3,[200,100,300,120]),('name','张甲',2,1,[10,130,100,150]),('qty',quantity,2,3,[200,130,300,150])]
  for bid,t,row,col,box in rows:d['pages'][0]['blocks'].append({'block_id':bid,'text':t,'row':row,'column':col,'bbox':box,'block_type':'table_cell','table_index':1,'page':1,'colspan':span if bid=='qh' else 1})
  return d
 def test_physical_trade_row(self):self.assertEqual(100,actual_equity_rows(self.table())[0]['shares'])
 def test_missing_span_is_single_physical_cell(self):
  d=self.table();next(b for b in d['pages'][0]['blocks'] if b['block_id']=='qh')['colspan']=None
  self.assertEqual(1,len(actual_equity_rows(d)))
 def test_other_column_holdings_subheader_not_trade_boundary(self):
  d=self.table();d['pages'][0]['blocks'][-2]['row']=3;d['pages'][0]['blocks'][-1]['row']=3
  d['pages'][0]['blocks'].append({'block_id':'other','page':1,'row':2,'column':4,'bbox':[350,121,450,129],'block_type':'table_cell','table_index':1,'text':'增持后持有股份'})
  self.assertEqual(1,len(actual_equity_rows(d)))
 def test_questionnaire_label_not_table_header(self):self.assertEqual([],actual_equity_rows(self.table(same_column=True)))
 def test_wide_merged_header_cannot_prove_quantity(self):self.assertEqual([],actual_equity_rows(self.table(span=2)))
 def test_percent_cell_cannot_be_share_count(self):self.assertEqual([],actual_equity_rows(self.table(quantity='0.2%')))
 def test_pure_plan_table_not_actual_trade(self):
  d=self.table();d['document']['title']='增持计划公告';self.assertEqual([],actual_equity_rows(d))
 def test_holdings_section_stops_trade_header(self):
  d=self.table();d['pages'][0]['blocks'][-2]['row']=4;d['pages'][0]['blocks'][-1]['row']=4
  d['pages'][0]['blocks'].append({'block_id':'stop','page':1,'row':3,'column':3,'bbox':[200,121,300,129],'block_type':'table_cell','table_index':1,'text':'增持后持有股份'})
  self.assertEqual([],actual_equity_rows(d))
 def client(self,thinking):
  from pipeline.model_pool_v1425 import CapabilityClient
  c=CapabilityClient.__new__(CapabilityClient);c.model='test-model';c.entry={'output_mode':'json_object','enable_thinking':thinking};c.config={'max_output_tokens':1000};return c
 def test_required_thinking_is_sent(self):
  b=self.client(True).build_body([],{'type':'json_schema','json_schema':{'schema':{'type':'object'}}});self.assertIs(b['enable_thinking'],True);self.assertEqual('json_object',b['response_format']['type'])
 def test_other_model_thinking_stays_false(self):
  self.assertIs(self.client(False).build_body([],{'type':'json_schema','json_schema':{'schema':{'type':'object'}}})['enable_thinking'],False)
 def test_invalid_thinking_setting_rejected(self):
  with self.assertRaises(ValueError):self.client('true').build_body([],{'type':'json_schema','json_schema':{'schema':{'type':'object'}}})
 def mixed_table(self):
  d=self.table();d['pages'][0]['blocks'].append({'block_id':'held','page':1,'row':1,'column':4,'bbox':[350,100,450,120],'block_type':'table_cell','table_index':1,'text':'增持后'})
  d['pages'][0]['blocks'].append({'block_id':'held_value','page':1,'row':2,'column':4,'bbox':[350,130,450,150],'block_type':'table_cell','table_index':1,'text':'1000'})
  return d
 def test_mixed_row_quantity_anchor_not_holdings(self):
  from pipeline.quality_v1424 import holding_anchor
  d=self.mixed_table();self.assertFalse(holding_anchor(next(b for b in d['pages'][0]['blocks'] if b['block_id']=='qty'),d))
 def test_mixed_row_holdings_anchor_still_blocked(self):
  from pipeline.quality_v1424 import holding_anchor
  d=self.mixed_table();self.assertTrue(holding_anchor(next(b for b in d['pages'][0]['blocks'] if b['block_id']=='held_value'),d))
 def role_event(self,d,name='盛甲(苏州)集团有限公司',refs=None):
  e=blank_event('equity','e');e['subject_name']=name;e['subject_role']='控股股东一致行动人'
  bs=d['pages'][0]['blocks'];set_field(e,'subject_role',e['subject_role'],bs if refs is None else [b for b in bs if b['block_id'] in refs]);return e
 def alias_role_doc(self):return document(['盛甲（苏州）集团有限公司（以下简称“盛甲苏州”）。','控股股东的一致行动人盛甲苏州本次实施增持。'])
 def test_explicit_role_grammar_accepted_with_alias_proof(self):
  from pipeline.quality_v1424 import role_proof
  d=self.alias_role_doc();self.assertTrue(role_proof(self.role_event(d),d))
 def test_role_proof_rejects_missing_alias_definition(self):
  from pipeline.business_sources_v1610 import cited_role_proof
  d=self.alias_role_doc();self.assertIsNone(cited_role_proof(self.role_event(d,refs=['b1']),d))
 def test_role_proof_rejects_other_subject(self):
  from pipeline.business_sources_v1610 import cited_role_proof
  d=self.alias_role_doc();self.assertIsNone(cited_role_proof(self.role_event(d,name='乙有限公司'),d))
 def test_role_variant_old_literal_checker_compatible(self):
  from pipeline.equity_sources_v1420 import literal_identity
  d=self.alias_role_doc();self.assertTrue(literal_identity(self.role_event(d),'subject_role',d))
 def test_source_registry_has_no_predicted_numeric_answers(self):
  from pipeline.protocol_v1425 import prepare_document
  d=document(['交易']);e=blank_event('equity','s');e['source_anchor']='b0';set_field(e,'subject_name','张甲',d['pages'][0]['blocks']);e['shares']=100
  with patch('pipeline.protocol_v1425.enrich',side_effect=lambda x,k:copy.deepcopy(x)),patch('pipeline.protocol_v1425.investment_history',side_effect=lambda x,k:x),patch('pipeline.business_sources_v1610.direct_rows',return_value=[e]):out=prepare_document(d,'equity')
  self.assertEqual('b0',out['source_business_registry_v1610']['views'][0]['anchor']);self.assertNotIn('shares',str(out['source_business_registry_v1610']));self.assertNotIn('source_business_registry_v1610',d)
 def test_global_source_registry_survives_partial_redetection(self):
  from pipeline.protocol_v1425 import source_contract
  d=document(['背景']);d['source_business_registry_v1610']={'views':[{'anchor':'original','subject':'张甲','kind':'source','name_refs':['definition']}]}
  e=blank_event('equity','other');e['source_anchor']='b0';set_field(e,'subject_name','张甲',d['pages'][0]['blocks'])
  with patch('pipeline.business_sources_v1610.direct_rows',return_value=[e]):c=source_contract(d,'equity')
  self.assertEqual('original',c['independent_source_views'][0]['anchor'])
 def prose_doc(self):return document(['盛甲集团有限公司（以下简称“盛甲”）。','盛甲通过交易所以集中竞价交易方式合计增持公司股份100股，占公司总股本的0.2%，本次增持计划已实施完毕。'])
 def test_prose_numeric_candidate_is_named_and_fractional(self):
  from pipeline.business_sources_v1610 import numeric_candidates
  d=self.prose_doc();e=blank_event('equity','e');e['subject_name']='盛甲集团有限公司'
  self.assertEqual({'.002'}, {str(c['value']).lstrip('0') for c in numeric_candidates(e,'change_ratio',d) if c.get('relation')=='explicit_named_actual_prose'})
 def test_prose_numeric_does_not_borrow_other_subject(self):
  from pipeline.business_sources_v1610 import numeric_candidates
  d=self.prose_doc();e=blank_event('equity','e');e['subject_name']='乙公司';self.assertEqual([],numeric_candidates(e,'shares',d))
 def test_prose_fill_requires_same_event_anchor(self):
  d=self.prose_doc();e=blank_event('equity','e');e['subject_name']='盛甲集团有限公司';e['event_status']='已完成'
  p,_,_=apply({'events':[e]},d,'equity',[{'record_id':'e','transaction_anchor':'b0'}]);self.assertIsNone(p['events'][0]['shares'])
 def test_prose_fill_from_explicit_actual_and_same_anchor(self):
  d=self.prose_doc();e=blank_event('equity','e');e['subject_name']='盛甲集团有限公司';e['event_status']='已完成'
  p,_,_=apply({'events':[e]},d,'equity',[{'record_id':'e','transaction_anchor':'b1'}]);self.assertEqual(100,p['events'][0]['shares']);self.assertEqual(.002,p['events'][0]['change_ratio']);self.assertIsNone(e['shares'])
 def ratio_event(self,d):
  e=copy.deepcopy(prose_equity(d)[0]);e['ratio_denominator']='公司总股本';return e
 def test_literal_actual_ratio_source_proof(self):
  from pipeline.business_sources_v1610 import cited_transaction_ratio
  d=self.prose_doc();self.assertTrue(cited_transaction_ratio(self.ratio_event(d),d,'b1'))
 def test_wrong_ratio_scale_rejected(self):
  from pipeline.business_sources_v1610 import cited_transaction_ratio
  d=self.prose_doc();e=self.ratio_event(d);e['change_ratio']=.2;self.assertIsNone(cited_transaction_ratio(e,d,'b1'))
 def test_wrong_ratio_denominator_rejected(self):
  from pipeline.business_sources_v1610 import cited_transaction_ratio
  d=self.prose_doc();e=self.ratio_event(d);e['ratio_denominator']='股东持股';self.assertIsNone(cited_transaction_ratio(e,d,'b1'))
 def test_ratio_ownership_proof_missing_rejected(self):
  from pipeline.business_sources_v1610 import cited_transaction_ratio
  d=self.prose_doc();e=self.ratio_event(d);e['evidence']['change_ratio']['block_ids']=['b1'];self.assertIsNone(cited_transaction_ratio(e,d,'b1'))
 def test_ratio_other_anchor_rejected(self):
  from pipeline.business_sources_v1610 import cited_transaction_ratio
  d=self.prose_doc();self.assertIsNone(cited_transaction_ratio(self.ratio_event(d),d,'b0'))
 def test_same_ratio_reference_completion_preserves_value_and_raw(self):
  from pipeline.business_sources_v1610 import cited_transaction_ratio
  d=self.prose_doc();e=self.ratio_event(d);e['evidence']['change_ratio']['block_ids']=['b1'];old=copy.deepcopy(e)
  p,cs,_=apply({'events':[e]},d,'equity',[{'record_id':e['record_id'],'transaction_anchor':'b1'}]);self.assertEqual(.002,p['events'][0]['change_ratio']);self.assertTrue(cited_transaction_ratio(p['events'][0],d,'b1'));self.assertEqual(old,e)
 def test_recover_does_not_mutate_cached_source_rows(self):
  from pipeline.business_sources_v1610 import recover
  d=self.prose_doc()
  with session():
   rows=prose_equity(d);old=copy.deepcopy(rows);recover({'events':[]},d,'equity',rows)
   self.assertEqual(old,prose_equity(d))
 def test_declared_contract_role_takes_priority_over_corporate_role(self):
  d=document(['甲方/转让方：甲集团有限公司','乙方/受让方：张乙']);e=blank_event('equity','e');e.update(subject_name='甲集团有限公司',subject_role='控股股东',event_type='协议转让',event_status='拟发生')
  p,cs,_=apply({'events':[e]},d,'equity',[{'record_id':'e','transaction_anchor':'b0'}]);self.assertEqual('转让方',p['events'][0]['subject_role']);self.assertEqual('控股股东',e['subject_role'])
 def test_contract_role_not_borrowed_by_non_party(self):
  d=document(['甲方/转让方：甲集团有限公司','乙方/受让方：张乙']);e=blank_event('equity','e');e.update(subject_name='张丙',event_type='协议转让',event_status='拟发生')
  p,_,_=apply({'events':[e]},d,'equity');self.assertIsNone(p['events'][0]['subject_role'])

if __name__=='__main__':unittest.main()
