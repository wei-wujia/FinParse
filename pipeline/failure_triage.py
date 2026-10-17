"""Actionable local dispositions; never auto-retry a request or close history."""
import re
from urllib.parse import urlencode
VERSION='failure-disposition-2'
RULES=(
 ('mixed_stage_disclosure','批量事项阶段不足','核对每个项目的中标或签约阶段及直接金额；未披露时保留待核，不均摊合计或自动重复请求',r'批量披露分别中标、签约'),
 ('transport_uncertain','传输待核','核对既有收件和账本；发送不确定时禁止自动重发',r'收件|传输|HTTP|连接|超时|发送状态'),
 ('source_conflict','原文冲突','保留冲突双方原页和空值，确认主体或更正链后处理',r'全称冲突|法律主体.*冲突|原文.*冲突'),
 ('event_coverage','事件覆盖或重复','检查独立源事项清单、实际期间和项目归属后回放',r'遗漏|未覆盖|未被覆盖|重复|源锚点|未绑定独立源'),
 ('scope_unresolved','范围待核','核对本次披露事项与历史、计划、进展的关系',r'范围|历史|本次事项'),
 ('role_binding','主体角色待核','核对实名及简称、从句所属主体和参与方角色',r'主体|身份|角色|姓名|职务'),
 ('field_semantics','字段口径待核','核对直接数值、单位、分母、时间性质及该字段所属事项',r'比例|分母|金额|股数|日期|口径|单位|报价|份额'),
 ('proof_unresolved','证据关系待核','定位原页与区块，补齐直接字段证明；不得借邻行或推算',r'证据|引用|引文|表头|单元|源关系'),
 ('contract_mismatch','协议或结构错误','检查字段契约、类型和空值原因，再用既有响应回放',r'.*'),
)
def classify(error,doc):
 e=error if isinstance(error,dict) else {'reason':str(error)}
 message=e.get('reason') or e.get('message') or str(error);ids=e.get('source_ids',[])
 code,label,action,_=next(r for r in RULES if re.search(r[3],message,re.I))
 bs={b['block_id']:b for p in doc.get('pages',[]) for b in p['blocks']}
 return {'code':code,'label':label,'reason':message,'path':e.get('path',e.get('field','')),'source_ids':ids,'pages':sorted({bs[i]['page'] for i in ids if i in bs}),'next_action':action,'automatic_API_retry':False}
def build(info,validation,doc,payload):
 items=[classify(e,doc) for e in validation.get('errors',[])]
 if info.get('status')=='partial_failure' or not doc.get('reliability',{}).get('valid',True):items.insert(0,{'code':'required_parse_gap','label':'必需区域解析不完整','reason':'原文尚未完整解析，不能按零事件或业务完成验收','pages':doc.get('reliability',{}).get('failed_pages',[]),'source_ids':[],'path':'parsed','next_action':'仅重试缺失的标准解析区域，保留原图和已有结果','automatic_API_retry':False})
 if not items and info.get('error'):items.append(classify(info['error'],doc))
 items=list({(x['code'],x['path'],x['reason'],tuple(x['source_ids'])):x for x in items}.values())
 for item in items:locate(item,info,doc,payload)
 nulls=[]
 for e in (payload or {}).get('events',[]):
  for f,why in e.get('null_reasons',{}).items():
   if e.get(f) is None:nulls.append({'record_id':e.get('record_id'),'field':f,'code':'source_not_determined','reason':why,'next_action':'保留空值及原文；新增直接证据后再处理','is_execution_failure':False})
 scope=(payload or {}).get('scope_label','待复核')
 return {'version':VERSION,'execution_status':info.get('status'),'scope_label':scope,'business_disposition':'待处理' if items else '范围外已说明' if scope=='相关但非目标公告' else '当前门禁通过','issues':items,'null_dispositions':nulls,'source_insufficiency_is_not_program_failure':True,'independent_extraction_quality':'未评测'}


def locate(item, info, doc, payload):
 """Attach direct field evidence, or explicitly labelled diagnostic context.

 A contextual page is a place to investigate, never a proof of the disputed
 value. Unknown locations remain explicit; no page or source ID is invented.
 """
 bs={b['block_id']:b for p in doc.get('pages',[]) for b in p['blocks']}
 events=(payload or {}).get('events',[])
 path=item.get('path','')
 match=re.search(r'events\[(\d+)\](?:\.([a-z_]+))?',path)
 index=int(match[1]) if match else None
 field=match[2] if match and match[2] else None
 if not field:
  words=re.findall(r'\b[a-z]+(?:_[a-z]+)+\b',path+' '+item['reason'])
  field=next((f for f in words if any(f in e.get('evidence',{}) for e in events)),None)
 candidates=[events[index]] if index is not None and index<len(events) else events
 ids=[i for i in item.get('source_ids',[]) if i in bs]
 basis='gate_source' if ids else 'unknown'
 if not ids and field:
  ids=list(dict.fromkeys(i for e in candidates for i in e.get('evidence',{}).get(field,{}).get('block_ids',[]) if i in bs))
  if ids:basis='candidate_field_evidence'
 if not ids:
  if item['code']=='scope_unresolved':pattern=r'关于|成交|中标|终止|调整|本次|进展'
  elif item['code']=='role_binding':pattern=r'中标|候选人|成交供应商|子公司|主体|增持计划|控股股东|拟中选|药品'
  elif item['code']=='source_conflict':pattern=r'以下简称|义务人|主体|股东名称'
  elif item['code']=='field_semantics':pattern=r'比例|股本|增持|减持|中标金额|报价'
  else:pattern=r'本次|项目|中标|增持|减持|转让'
  ids=[b['block_id'] for b in bs.values() if re.search(pattern,re.sub(r'\s+','',b.get('text','')))][:16]
  if not ids:ids=[b['block_id'] for b in bs.values() if re.search(r'关于|本次|项目',re.sub(r'\s+','',b.get('text','')))][:8]
  if ids:basis='diagnostic_context'
 if item['code']=='source_conflict':
  ids=list(dict.fromkeys(ids+[i for e in candidates for i in e.get('evidence',{}).get('subject_name',{}).get('block_ids',[]) if i in bs]+[b['block_id'] for b in bs.values() if b.get('block_type')=='table_cell' and re.search('有限公司|有限责任公司',re.sub(r'\s+','',b['text']))]))
  if ids:basis='conflict_comparison'
 item['source_ids']=ids
 item['pages']=sorted({bs[i]['page'] for i in ids})
 item['field']=field or ('scope_label' if path=='scope_label' else None)
 item['record_id']=candidates[0].get('record_id') if len(candidates)==1 else None
 item['current_candidates']=[{'record_id':e.get('record_id'),'subject':e.get('subject_name',e.get('winning_entity',e.get('shareholder_name'))),'field':field,'value':e.get(field) if field else None,'values':{k:v for k,v in e.items() if k not in ('evidence','null_reasons') and v is not None}} for e in candidates]
 item['location_basis']=basis
 item['location_notice']='仅为诊断上下文，不构成争议字段已获证明' if basis=='diagnostic_context' else '当前候选引用仍需核对，定位不表示通过' if basis=='candidate_field_evidence' else '正文及表单主体对照，原文冲突尚未裁定' if basis=='conflict_comparison' else '检查器定位原文' if basis=='gate_source' else '当前解析未找到可靠位置'
 item['locations']=[{'source_id':i,'page':bs[i]['page'],'bbox':bs[i].get('bbox'),'quote':bs[i]['text'],'basis':basis} for i in ids]
 item['stage']='当前候选检查'
 aid=info.get('announcement_id') or doc.get('document',{}).get('announcement_id')
 params={'doc':aid or ''}
 if info.get('run_id'):params['run']=info['run_id']
 if item['pages']:params['page']=item['pages'][0]
 if field:params['field']=field
 if ids:params['sources']=','.join(ids)
 params['location_basis']=basis
 if index is not None:params['event']=index
 item['review_url']='/#/results?'+urlencode(params)
 return item
