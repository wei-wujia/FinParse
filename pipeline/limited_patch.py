"""Only explicit failed fields, new model values tracked apart from reference fixes."""
import copy,json,re
import jsonschema
from .type_specs import schema,fields,NOTES
from .reference_patch import apply as apply_one
from .review_batch import check

def targets(payload,doc,kind):
    result=[]
    for e in payload['events']:
        errors=check({**payload,'events':[e]},doc,kind)['errors'];names=[]
        for f in fields(kind):
            if any(re.search(r'(?:^|/)'+re.escape(f)+r':',error) for error in errors):names.append(f)
        if '计划原文不能支持实际完成状态' in errors:names.append('event_status')
        if '条件或多日期不得标准化为确定日期' in errors:names+=['date_start','date_end','date_kind']
        if '未实施事件不得推定变动后持股' in errors:names+=['holding_after','holding_ratio_after']
        if names:result.append({'record_id':e['record_id'],'field_names':list(dict.fromkeys(names)),'errors':errors})
    if sum(len(t['field_names']) for t in result)>24:raise ValueError('限定修复字段超过24项，保留待复核')
    return result

def build(doc,kind,selected,trace):
    bs=[b for p in doc['pages'] for b in p['blocks'] if b['text'].strip()];aliases={f'B{i:04d}':b['block_id'] for i,b in enumerate(bs,1)}
    reverse={v:k for k,v in aliases.items()};properties={};record_by_id={t['record_id']:t for t in trace}
    event_schema=schema(kind)['properties']['events']['items']['properties'];tasks=[]
    for t in selected:
        fp={}
        for f in t['field_names']:
            fp[f]={'type':'object','properties':{'value':event_schema[f],'null_reason':{'type':'string','minLength':1},
                'evidence_refs':{'type':'array','items':{'type':'string','enum':list(aliases)},'maxItems':12}},'required':['value','null_reason','evidence_refs'],'additionalProperties':False}
        properties[t['record_id']]={'type':'object','properties':fp,'required':t['field_names'],'additionalProperties':False}
        tasks.append({**t,'source_anchor':reverse.get(record_by_id[t['record_id']]['transaction_anchor'])})
    wire={'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}
    data={'type':kind,'tasks':tasks,'blocks':[{'id':reverse[b['block_id']],'page':b['page'],'text':b['text'],'bbox':[round(v,2) for v in b['bbox']],
        'cell':[b.get(k) for k in ('table_index','row','column')]} for b in bs],'cross_page_links':doc.get('multitype_structure',{}).get('links',[])}
    msgs=[{'role':'system','content':'限定字段修复。只依据原文和错误，不提供旧模型值或标注答案。事件锚点仅定位，不是答案。\n'+NOTES+
        '\n只返回指定事件的指定字段。不要新增/删除事件。非空字段引用直接数据、正确单位及前后表头；不要引用整行多数字。没有直接信息则null及具体理由，空引用。明确未实施0股记录的状态为未实施；仅计划期届满不代表已交易。变动比例不从持股前后推算。所有比例统一0到1。'},
        {'role':'user','content':json.dumps(data,ensure_ascii=False,separators=(',',':'))}]
    return msgs,wire,aliases

def apply(raw,payload,doc,wire,aliases):
    jsonschema.Draft202012Validator(wire).validate(raw);fixed=copy.deepcopy(payload);changes=[]
    for eid,fs in raw.items():
        one={'type':'object','properties':{'record_id':{'const':eid},'fields':wire['properties'][eid]},'required':['record_id','fields'],'additionalProperties':False}
        if '$defs' in wire:one['$defs']=copy.deepcopy(wire['$defs'])
        fixed,cs=apply_one({'record_id':eid,'fields':fs},fixed,doc,one,aliases);changes+=cs
    return fixed,changes
