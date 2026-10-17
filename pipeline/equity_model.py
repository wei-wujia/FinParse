"""Source-only model requests; new contract permits truly empty null references."""
import copy,json
from .model_coverage import requests as previous_requests,coverage as prior_coverage
from .equity_sources import NOTES,source_hints,tables,norm,numeric
from .model_trial import compact_schema
from .limited_patch import build as prior_build
from .multitype_refs import build as original_build

def translate(value,reverse):
    if isinstance(value,str):return reverse.get(value,value)
    if isinstance(value,dict):return {k:translate(v,reverse) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [translate(v,reverse) for v in value]
    return value

def requests(packet,parts,kind):
    rs=previous_requests(packet,parts,kind)
    for r in rs:
        r['messages'][0]['content']+='\n'+NOTES+'\n增持金额界限计划没有明确交易股数时，transaction_anchor取该主体计划金额下限/上限数据格；不能将已有持股格冒充本次交易。其他交易仍按独立交易股数格/完整独立正文交易条款定位。'
        data=json.loads(r['messages'][1]['content']);data['source_relations_v1420']=translate(source_hints(r['document']),{v:k for k,v in r['aliases'].items()});r['messages'][1]['content']=json.dumps(data,ensure_ascii=False,separators=(',',':'))
        wire=copy.deepcopy(r['wire']);event=wire['properties']['events']['items']
        for category in ('holding_headers','ratio_unit_refs'):
            for spec in event.get('properties',{}).get(category,{}).get('properties',{}).values():spec['minItems']=0
        r['wire']=wire;r['response_format']={'type':'json_schema','json_schema':{'name':'equity_sources_v1420','strict':True,'schema':wire}}
    return rs

def build_current(doc,kind,focus_ids=None):
    msgs,wire,aliases=original_build(doc,kind,focus_ids)
    packet={'requests':[{'messages':msgs,'response_format':{'type':'json_schema','json_schema':{'schema':wire}},'aliases':aliases}],
            'plan':{'items':[{'focus_ids':focus_ids or [b['block_id'] for p in doc['pages'] for b in p['blocks'] if b['text'].strip()],'context_ids':doc.get('chunk_context_ids',[])}]}}
    part={'document':doc,'wire':wire,'aliases':aliases,'part':1,'parts':1}
    r=requests(packet,[part],kind)[0]
    return r['messages'],r['wire'],r['aliases']

def build_patch(doc,kind,selected,trace):
    msgs,wire,aliases=prior_build(doc,kind,selected,trace)
    msgs[0]['content']+='\n'+NOTES
    data=json.loads(msgs[1]['content']);data['source_relations_v1420']=translate(source_hints(doc),{v:k for k,v in aliases.items()});msgs[1]['content']=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    return msgs,compact_schema(wire),aliases

def coverage(doc,kind,parts,audits):
    cv=prior_coverage(doc,kind,parts,audits)
    if kind!='equity':return cv
    events=[e for a in audits for e in (a.get('reference_repaired_payload') or {}).get('events',[])];expected=[]
    for local in tables(doc).values():
        hs=[b for b in local if '金额' in norm(b['text']) and ('下限' in b['text'] or '上限' in b['text']) and ('拟' in b['text'] or '计划' in b['text'])]
        names=[b for b in local if norm(b['text']) in ('姓名','股东名称','增持主体')]
        if len(hs)!=1 or len(names)!=1:continue
        h,n=hs[0],names[0]
        for cell in local:
            if cell['column']!=h['column'] or cell['row']<=h['row'] or not numeric(cell):continue
            ident=[b for b in local if b['column']==n['column'] and b['row']==cell['row'] and norm(b['text']) not in ('合计','总计','小计')]
            if len(ident)==1:expected.append((norm(ident[0]['text']),cell['block_id']))
    if expected:
        actual=[norm(e['subject_name'] or '') for e in events]
        for name,anchor in expected:
            if actual.count(name)!=1:cv['errors'].append('独立计划主体漏标或重复：'+name)
        traces=[t for a in audits for t in a.get('source_trace',[])];anchors={t['transaction_anchor'] for t in traces}
        missing=[a for _,a in expected if a not in anchors]
        if missing:cv['errors'].append('计划界限行锚点遗漏或误用已有持股格：'+','.join(missing))
        cv['plan_rows']=[{'subject':n,'anchor':a} for n,a in expected]
    cv['errors']=list(dict.fromkeys(cv['errors']));cv['valid']=not cv['errors'];return cv
