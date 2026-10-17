"""Versioned reference expansion. Frozen prepared inputs remain compatible."""
import copy,jsonschema
from .multitype_refs import project_rows as frozen_project_rows
from .type_specs import fields

def project_rows(doc):
    focal=doc.get('disclosed_focal_scope_v150',{})
    if focal.get('anchor'):return [focal['anchor']]
    registry=doc.get('source_business_registry_v1610')
    if registry and registry.get('version')=='priced-bid-prose-1.6.11':return [v['anchor'] for v in registry['views']]
    history={r['anchor'] for r in doc.get('contextual_transactions_v1423',[])}
    return [i for i in frozen_project_rows(doc) if i not in history]

def expand(raw,doc,kind,wire,aliases):
    jsonschema.Draft202012Validator(wire).validate(raw)
    bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']};result=copy.deepcopy(raw);trace=[];anchors=set()
    if result['scope_label']=='目标公告' and not result['events'] and 'chunk_focus_ids' not in doc:raise ValueError('目标公告不能输出零事件')
    for e in result['events']:
        if not e['event_type'] or not e['project_name' if kind=='bid' else 'subject_name']:raise ValueError('真实模型事件缺少项目/主体或类型')
        anchor=aliases[e.pop('transaction_anchor')]
        if anchor in anchors:raise ValueError('重复交易锚点：同一原表行不可重复创建事件')
        anchors.add(anchor);refs=e.pop('evidence_refs');headers=e.pop('holding_headers',{});units=e.pop('ratio_unit_refs',{});e['evidence']={}
        for f in fields(kind):
            chosen=list(dict.fromkeys(aliases[x] for x in refs[f]+headers.get(f,[])+units.get(f,[])))
            if e[f] is not None and not chosen:raise ValueError(f'{e["record_id"]}/{f}: 非空字段缺少模型选择的证据')
            blocks=[bs[i] for i in chosen]
            e['evidence'][f]={'page':sorted({b['page'] for b in blocks}),'block_ids':chosen,'quotes':[b['text'] for b in blocks],'table_location':' / '.join(f'p{b["page"]}:t{b.get("table_index","正文")}:r{b.get("row","")}:c{b.get("column","")}' for b in blocks),'status':'模型选择引用/程序原文复制' if chosen else '缺失'}
        trace.append({'record_id':e['record_id'],'transaction_anchor':anchor,'evidence_method':'仅展开模型所选区块；不补造缺失引用','business_values_unchanged':True})
    required={i for i in project_rows(doc) if i in bs and ('chunk_focus_ids' not in doc or i in doc['chunk_focus_ids'])} if kind=='bid' else set()
    if required and anchors!=required:raise ValueError('项目行覆盖不完整：遗漏 '+','.join(sorted(required-anchors)))
    return result,trace
