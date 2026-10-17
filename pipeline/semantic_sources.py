"""Shared source semantics. Inputs are parsed source only, never review answers.

Providers return independent views and field proofs. A source span plus its
semantic subject/project is the identity; numerical equality is never identity.
"""
from .source_text import norm, unique, blocks
import copy,re,hashlib
from decimal import Decimal
from .source_cache import source_lookup
from .multitype import blank_event,set_field

VERSION='semantic-source-contract-2'
ROLE_ORDER=('控股股东及实际控制人','实际控制人','控股股东','控股股东一致行动人','一致行动人','持股5%以上股东','第一大股东','董事','高级管理人员')
NUM=r'\d[\d,，]*(?:\.\d+)?'
DATE=r'\d{4}年\d{1,2}月\d{1,2}日'
def clauses(doc):
 from .source_rules import clauses as provider
 return provider(doc)
def names(subject,doc):
 from .equity_sources import identity_names
 return identity_names(subject,doc)
def put(e,f,v,rr):
 if v is not None and rr:set_field(e,f,v,unique(rr))
def number(s,unit='',ratio=False):
 from .source_rules import value
 return value(s,unit,ratio)
def key(doc,kind,anchor,subject,item):
 return hashlib.sha256('|'.join((doc.get('source_sha256',''),kind,anchor,norm(subject),norm(item))).encode()).hexdigest()[:24]

@source_lookup
def roles(subject,doc):
 from .field_quality import current
 from .field_proofs import listed_role_proofs
 out=[]
 for c in clauses(doc):
  if not all(current(b,doc) for b in c['refs']):continue
  t=c['text']
  for n,defs in names(subject,doc).items():
   if not n:continue
   # A concert party belongs to the named controlling shareholder. The
   # controlling role must not leak through the possessive to the party.
   concert=re.search(r'控股股东[^。；]{0,100}的一致行动人'+re.escape(n),t)
   concert=concert or re.search(r'控股股东[^。；]{2,90}及其一致行动人'+re.escape(n),t)
   concert=concert or re.search(re.escape(n)+r'作为[^。；]{0,80}控股股东[^。；]{0,60}的一致行动人',t)
   if concert and not re.search(r'(?:不是|并非|不属于)$',t[max(0,concert.start()-5):concert.start()]):
    out.append({'value':'控股股东一致行动人','refs':unique(c['refs']+defs),'relation':'named_possessive_concert','source_text':concert[0]})
   for role in ROLE_ORDER:
    pat=re.escape(role).replace('及',r'(?:及|、)').replace('持股5%以上',r'持股5%以上(?:的)?')
    patterns=[pat+r'(?:之一|的)?'+re.escape(n)+r'(?:先生|女士)?',re.escape(n)+r'(?:先生|女士)?[，,]?(?:为|是|系)(?:本公司|公司)?'+pat+r'(?=[，,。；]|$)']
    for pattern in patterns:
     for m in re.finditer(pattern,t):
      if re.search(r'(?:非|不是|并非|不属于|原|曾任)$',t[max(0,m.start()-5):m.start()]):continue
      if role=='控股股东' and concert and m.start()>=concert.start() and m.end()<=concert.end():continue
      out.append({'value':role,'refs':unique(c['refs']+defs),'relation':'named_affirmative_role','source_text':m[0]})
 out+=listed_role_proofs(subject,doc)
 out=list({(r['value'],tuple(sorted(b['block_id'] for b in r['refs']))):r for r in out}.values())
 return sorted(out,key=lambda r:(ROLE_ORDER.index(r['value']),len(r['refs'])))

@source_lookup
def actual_disclosure_rows(doc):
 """Named prose linked to ONE disclosure form, direct trade and interval.

 The form may continue across pages and identify a share class instead of a
 shareholder in its trade row. The issuer's capital denominator is literal.
 """
 from .equity_sources import tables,aliases
 from .source_rules import timing
 from .field_quality import current
 ts=tables(doc);owners=[]
 for local in ts.values():
  for h in local:
   if norm(h['text'])!='信息披露义务人':continue
   cells=[b for b in local if b['row']==h['row'] and b['column']>h['column'] and re.fullmatch(r'[\u4e00-\u9fffA-Za-z()]{3,70}(?:有限公司|有限责任公司)',norm(b['text']))]
   if len(cells)==1:owners.append((norm(cells[0]['text']),[h,cells[0]]))
 if len({n for n,_ in owners})!=1:return []
 owner=owners[0][0];out=[]
 for c in clauses(doc):
  if not all(current(b,doc) for b in c['refs']):continue
  t=c['text']
  for n,defs in names(owner,doc).items():
   # The subject explicitly precedes the actual transaction. Exclude group
   # totals, plans and bounds instead of deriving current shares from holdings.
   m=re.search(re.escape(n)+r'(?:作为[^。；]{1,100}，)?(?:于)?('+DATE+r'至'+DATE+r')(?:期间)?通过(集中竞价(?:交易)?|大宗交易)(增持|减持)(?:公司)?(?:境内上市外资股(?:\(B股\))?|股份|股票)('+NUM+r')股[，,]占([^。；，,]{2,35}总股本)(?:的比例为|的|比例为)?('+NUM+r')%',t)
   if not m or re.search('拟|不超过|不低于|计划',m[0]):continue
   # Require a real transaction table, one share-kind row, and a matching
   # directly disclosed quantity. Equal valued independent rows remain ambiguous.
   found=[]
   for local in ts.values():
    hs=[h for h in local if re.fullmatch(r'(?:增持|减持)股数\(股\)',norm(h['text']))]
    if len(hs)!=1:continue
    for v in local:
     if v['row']<=hs[0]['row'] or v['column']!=hs[0]['column'] or number(v['text'])!=number(m[4]):continue
     stock=[b for b in local if b['row']==v['row'] and re.fullmatch(r'[AB]股',norm(b['text']))]
     if len(stock)!=1:continue
     ratio_heads=[h for h in local if re.fullmatch(r'(?:增持|减持)比例\(%\)',norm(h['text']))]
     ratio_cells=[b for b in local if b['row']==v['row'] and any(b['column']==h['column'] for h in ratio_heads)]
     if len(ratio_heads)!=1 or len(ratio_cells)!=1 or number(ratio_cells[0]['text'],ratio=True)!=number(m[6],ratio=True):continue
     found.append([v,hs[0],stock[0]])
   if len(found)!=1:continue
   rr=unique(c['refs']+defs+owners[0][1]);anchor=found[0][0]['block_id']
   e=blank_event('equity','source-disclosure-'+anchor);e['source_anchor']=anchor
   for f,v in [('subject_name',owner),('event_type',m[3]),('direction','增加' if m[3]=='增持' else '减少'),('change_method',m[2]),('event_status','已发生'),('shares',number(m[4])),('shares_raw',m[4]+'股'),('change_ratio',number(m[6],ratio=True)),('ratio_denominator','公司总股本')]:put(e,f,v,rr+(found[0] if f in ('shares','shares_raw') else []))
   timing(e,m[1],rr);out.append(e)
 # Different clauses with contradictory actual windows cannot be resolved by
 # numerical equality. Alias variants of the SAME clause are one proof.
 result=list({(e['source_anchor'],e['date_start'],e['date_end'],e['subject_name']):e for e in out}.values())
 if len({e['source_anchor'] for e in result})!=len(result):return []
 return result

@source_lookup
def product_awards(doc):
 """Independently priced product groups under a named current award."""
 from .source_rules import title_refs,refs_for
 if not doc.get('document') or not doc.get('pages'):return []
 title,tr=title_refs(doc)
 if not re.search('中标|中选',title):return []
 from business_relations import investment_scope
 # Construction/design fee components of one historical project are not
 # independent products. The focal source provider handles investment notices.
 if investment_scope(doc):return []
 issuer=[b for p in doc['pages'][:1] for b in p['blocks'] if b['block_type']!='table_cell' and re.fullmatch(r'[\u4e00-\u9fffA-Za-z()]{3,70}股份有限公司',norm(b['text']))]
 if len(issuer)!=1:return []
 company=norm(issuer[0]['text']);out=[]
 cs=clauses(doc)
 projects=[(m[1],c['refs']) for c in cs for m in re.finditer(r'[“《]([^”》]{5,120}采购)中标公告[”》]',c['text'])]
 for c in cs:
  t=c['text']
  if '中标' not in t or re.search('预计中标|候选|历史|去年',t):continue
  # Scope ends at the next explicit subject, never across another company's
  # product list. One source line can hold several independent products.
  subjects=list(re.finditer(r'(?:公司子公司([\u4e00-\u9fff()]{3,50}(?:有限公司|有限责任公司))|公司)中标',t))
  for i,s in enumerate(subjects):
   end=subjects[i+1].start() if i+1<len(subjects) else len(t)
   segment=t[s.end():end];winner=s[1] or company
   for m in re.finditer(r'(?:^|[、，,])([\u4e00-\u9fffA-Za-z()]{1,30})('+NUM+r')(万元|亿元|元)',segment):
    product=m[1];amount=number(m[2],m[3]);a=s.end()+m.start();z=s.end()+m.end()
    rr=unique(refs_for(c,a,z)+refs_for(c,s.start(),s.end())+([issuer[0]] if not s[1] else []))
    if not rr or re.search('合计|总计|金额|投资',product):continue
    anchor=refs_for(c,a,z)[0]['block_id'];sid=key(doc,'bid',anchor,winner,product+':'+str(a))
    e=blank_event('bid','source-product-'+sid);e['source_anchor']=anchor;e['source_semantic_key']=sid
    project=(projects[0][0]+'：' if len(projects)==1 else '')+product
    if len(projects)==1:rr=unique(rr+projects[0][1])
    for f,v in [('winning_entity',winner),('project_name',project),('event_type','正式中标'),('event_status','已中标'),('amount',amount),('amount_raw',m[2]+m[3]),('amount_scope','标段金额')]:put(e,f,v,rr+tr)
    out.append(e)
 return out if len(out)>1 else []

@source_lookup
def succession_rows(doc):
 from .source_rules import title_refs
 if not doc.get('document') or not doc.get('pages'):return []
 title,tr=title_refs(doc)
 if not title:
  tr=[b for b in doc['pages'][0]['blocks'] if b['block_type']!='table_cell'][:7];title=norm(''.join(b['text'] for b in tr))
 if not re.search('权益变动.*进展|控股股东.*进展',title):return []
 cs=clauses(doc);pending=[c for c in cs if re.search('股份尚未完成|登记过户程序',c['text']) and '尚未完成' in c['text']]
 if not pending:return []
 out=[]
 for c in cs:
  m=re.search(r'([\u4e00-\u9fff]{3,45}(?:有限责任公司|有限公司))\(以下简称[“"]([^”"]+)[”"]\)承继([\u4e00-\u9fff]{3,45}(?:有限责任公司|有限公司))',c['text'])
  if not m:continue
  recipient=re.sub(r'^.*?(?:系|由)', '',m[1]);rr=unique(c['refs']+pending[0]['refs']+tr)
  e=blank_event('equity','source-succession-'+c['refs'][0]['block_id']);e['source_anchor']=c['refs'][0]['block_id']
  for f,v in [('subject_name',recipient),('subject_role','受让方'),('counterparty',m[3]),('event_type','其他股份变动'),('direction','受让'),('event_status','进行中')]:put(e,f,v,rr)
  for f in ('shares','change_ratio','date_start','date_end'):e['null_reasons'][f]='原文明示承继及尚未完成登记过户；未披露本次确定数量/比例或实际过户日，历史披露日期不能替代'
  out.append(e)
 return list({e['subject_name']:e for e in out}.values()) if len({e['subject_name'] for e in out})==1 else []

@source_lookup
def direct_rows(doc,kind):
 if kind=='equity':
  from .source_actuals import direct_rows as actuals
  return actual_disclosure_rows(doc) or succession_rows(doc) or actuals(doc)
 if kind=='bid':
  from .source_disclosures import bid_rows
  return product_awards(doc) or bid_rows(doc)
 return []

def field_candidates(event,field,doc):
 out=[]
 if field not in ('shares','change_ratio'):return out
 from .source_actuals import direct_rows as actuals
 for e in actual_disclosure_rows(doc)+actuals(doc):
  if norm(e['subject_name']) not in names(event.get('subject_name'),doc):continue
  if event.get('event_type') and event['event_type']!=e['event_type']:continue
  if event.get('date_start') and event['date_start']!=e['date_start']:continue
  rr=[blocks(doc)[i] for i in e['evidence'][field]['block_ids']]
  out.append({'value':Decimal(str(e[field])),'refs':rr,'source_anchor':e['source_anchor'],'relation':'explicit_named_actual_prose','raw':e['shares_raw'],'denominator':e['ratio_denominator']})
 return out

def cited_succession_role(e,doc):
 for src in succession_rows(doc):
  ids=src['evidence']['subject_role']['block_ids']
  if e.get('subject_name')==src['subject_name'] and e.get('subject_role')=='受让方' and set(ids)<=set(e['evidence']['subject_role']['block_ids']):return ids
 return None

def inventory(doc,kind):
 return [{'anchor':e['source_anchor'],'semantic_key':e.get('source_semantic_key',e['source_anchor']),'source_ids':list(dict.fromkeys(i for f in e['evidence'].values() for i in f['block_ids'])),'subject':e.get('subject_name',e.get('winning_entity')),'project':e.get('project_name'),'project_identifier':e.get('project_identifier'),'participant_roles':e.get('source_participant_roles',{}),'amount':e.get('amount'),'event_type':e['event_type'],'kind':'shared_semantic_source'} for e in direct_rows(doc,kind)]

def matches(e,row):
 from .event_identity import matches as match
 return match(e,row)

def clean_rows(doc,kind):
 from .source_disclosures import scope_proof
 proof=scope_proof(doc,kind)
 if proof:return {'scope_label':proof['scope_label'],'scope_reason':proof['scope_reason'],'events':[]},[]
 from .source_business import complete_fields
 from .type_specs import fields
 rows=copy.deepcopy(direct_rows(doc,kind))
 if not rows:return None,[]
 p={'scope_label':'目标公告','scope_reason':'整份原文的具名主体、实际期间、交易表或独立产品直接条款；正文与表单是同一事项的证明视图，不按数值合并','events':rows}
 p=complete_fields(p,doc,kind);trace=[]
 for e in p['events']:
  trace.append({'record_id':e['record_id'],'transaction_anchor':e.pop('source_anchor'),'semantic_key':e.pop('source_semantic_key',None),'holding_headers':{},'ratio_unit_refs':{},'source_semantics':VERSION})
  for k in list(e):
   if k not in fields(kind)+['record_id','null_reasons','evidence']:e.pop(k)
 return p,trace

def apply(payload,doc,kind):
 """Conservative field changes only; never computes amounts or allocations."""
 from .source_business import null
 p=copy.deepcopy(payload);changes=[]
 if not p:return p,changes
 bs=blocks(doc)
 for e in p['events']:
  if kind!='bid':continue
  for f in ('amount','company_amount','consortium_share_ratio'):
   if e.get(f) is None:continue
   rr=[bs[i] for i in e['evidence'][f]['block_ids'] if i in bs];t=norm(''.join(b['text'] for b in rr))
   reason=None
   if f in ('amount','company_amount') and '投标报价' in t and not re.search('确定中标金额|中标金额为|合同金额为',t):reason='引用是投标报价，尚未形成确定中标/合同金额；报价及税口径保留原文，不乘份额计算'
   if f=='consortium_share_ratio' and '中标份额' in t and '联合体' not in t:reason='中标份额不证明联合体权益份额；原百分比保留原文，禁止相乘或推定'
   if reason:
    before=copy.deepcopy({'value':e[f],'evidence':e['evidence'][f]});null(e,f,reason)
    if f=='amount':null(e,'amount_scope','只有投标报价，没有确定中标金额口径；原始报价另保留')
    changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':None,'reason':reason,'source_ids':[b['block_id'] for b in rr],'method':VERSION,'not_raw_model_score':True})
 return p,changes

def issues(payload,doc,kind):
 """The same source definitions used by extraction and normalization."""
 out=[];rows=inventory(doc,kind);events=(payload or {}).get('events',[])
 if rows:
  for row in rows:
   hits=[e for e in events if matches(e,row)]
   if len(hits)!=1:out.append({'category':'business','code':'semantic_coverage_missing' if not hits else 'semantic_duplicate','path':'events','reason':'独立源事项未覆盖' if not hits else '同一源事项重复输出','source_ids':row['source_ids'],'semantic_key':row['semantic_key']})
  for n,e in enumerate(events):
   if not any(matches(e,r) for r in rows):out.append({'category':'business','code':'semantic_unbound_event','path':f'events[{n}]','reason':'候选事件未绑定独立源事项；不能用合计或持股汇总代替','source_ids':[]})
 if kind=='bid':
  bs=blocks(doc)
  for n,e in enumerate(events):
   for f in ('amount','company_amount','consortium_share_ratio'):
    if e.get(f) is None:continue
    t=norm(''.join(bs[i]['text'] for i in e['evidence'][f]['block_ids'] if i in bs))
    if (f in ('amount','company_amount') and '投标报价' in t and not re.search('确定中标金额|中标金额为|合同金额为',t)) or (f=='consortium_share_ratio' and '中标份额' in t and '联合体' not in t):out.append({'category':'business','code':'semantic_field_scope','path':f'events[{n}].{f}','reason':'报价或中标份额不符合标准字段的业务口径','source_ids':e['evidence'][f]['block_ids']})
 return out

def relationships(payload,doc,kind,trace=(),original=None,coverage=None):
 """Serializable relationship record, separate from the fixed field schema."""
 views=[];bs=blocks(doc);trace_by={t['record_id']:t for t in trace}
 for e in (payload or {}).get('events',[]):
  t=trace_by.get(e['record_id'],{});subject=e.get('subject_name',e.get('winning_entity',e.get('shareholder_name')))
  anchor=t.get('transaction_anchor') or e.get('source_anchor')
  views.append({'record_id':e['record_id'],'view_id':t.get('semantic_key') or e.get('source_semantic_key') or key(doc,kind,anchor or '',subject or '',e.get('project_identifier') or e.get('project_name') or e.get('subject_role') or ''),
   'source_anchor':anchor,'subject':subject,'participant_role':e.get('subject_role'),'corporate_roles':[r['value'] for r in roles(subject,doc)] if kind=='equity' else [],
   'event_type':e.get('event_type'),'status':e.get('event_status'),'actual_interval':[e.get('date_start'),e.get('date_end')],'date_kind':e.get('date_kind'),
   'project':e.get('project_name'),'project_identifier':e.get('project_identifier'),'ratio_denominator':e.get('ratio_denominator'),'amount_scope':e.get('amount_scope'),
   'field_proofs':{f:{'value':e.get(f),'source_ids':v['block_ids'],'pages':v['page'],'null_reason':e.get('null_reasons',{}).get(f)} for f,v in e['evidence'].items()},
   'not_a_distinct_economic_total':e.get('subject_role') in ('受让方','转让方')})
 dispositions=[]
 for part,a in enumerate((original or {}).get('part_audits',[]),1):
  raw=a.get('raw_payload')
  if raw is None:
   dispositions.append({'part':part,'disposition':'raw_not_expandable','reason':'原始响应不能展开，收件和原错误完整保留；源程序结果不回算模型成绩'});continue
  for e in raw.get('events',[]):
   subject=e.get('subject_name',e.get('winning_entity',e.get('shareholder_name')))
   hits=[v for v in views if matches(e,{'subject':v['subject'],'project':v['project'],'project_identifier':v['project_identifier'],'event_type':v['event_type']}) and (not e.get('date_start') or not v['actual_interval'][0] or e['date_start']==v['actual_interval'][0]) and (not e.get('subject_role') or not v['participant_role'] or e['subject_role']==v['participant_role'])]
   dispositions.append({'part':part,'raw_record_id':e['record_id'],'disposition':'bound_to_source_view' if len(hits)==1 else 'source_reconstructed_separately','source_view_ids':[v['view_id'] for v in hits] if len(hits)==1 else [],'reason':'按本公告主体、项目、参与方视角和实际期间关联；不以数值相同关联，不跨公告合并'})
 return {'version':VERSION,'source_sha256':doc.get('source_sha256'),'kind':kind,'views':views,'coverage':coverage or {},'raw_candidate_dispositions':dispositions,'source_only':True,'uses_AI_annotations':False,'source_program_not_model_score':True,'independent_extraction_quality':'未评测'}
