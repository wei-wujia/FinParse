"""Unique semantic cell references and explicit-clause ownership; no business value guesses."""
import copy,re
from decimal import Decimal
from .source_review import blocks,numeric,row_identity,check as previous_check,consolidate
from .cell_evidence import covers,value_of
from .multitype_structure import norm,section_at,temporal_at
from .multitype import set_field
VERSION='v1418-complex-cell-1'
HOLDINGS=('holding_before','holding_after','holding_ratio_before','holding_ratio_after')

def holding_headers(field,cell,local):
    # PDF table extractors often represent a merged two-row header as a
    # rectangle ending exactly at the data row.  Treat a header as related
    # when it is above the value cell and its horizontal span overlaps the
    # value column by at least 80%; never use a neighbouring column.
    def header_related(h):
        if numeric(h) or h.get('page')!=cell.get('page') or h.get('table_index')!=cell.get('table_index'):
            return False
        if covers(h,cell): return True
        overlap=max(0,min(h['bbox'][2],cell['bbox'][2])-max(h['bbox'][0],cell['bbox'][0]))
        width=max(1,cell['bbox'][2]-cell['bbox'][0])
        return h['bbox'][3] <= cell['bbox'][1]+0.5 and overlap/width >= .80
    hs=[h for h in local if header_related(h)]
    word='前' if field.endswith('before') else '后';opposite='后' if word=='前' else '前'
    def group(h,w):return w in norm(h['text']) and bool(re.search('持有股份|权益变动|增持|减持|持股|协议转让',norm(h['text'])))
    parents=[h for h in hs if group(h,word)]
    conflicts=[h for h in hs if group(h,opposite)]
    if 'ratio' in field:
        leaves=[h for h in hs if '比例' in norm(h['text']) and not group(h,word) and not group(h,opposite)]
    else:
        leaves=[h for h in hs if re.fullmatch(r'(?:持股数量|持股量|股数)(?:\(股\))?',norm(h['text']))]
    if len(parents)!=1 or len(leaves)!=1 or conflicts:return []
    return parents+leaves

def scope_matches(cell,selected):
    for b in selected:
        if b['page']!=cell['page']:continue
        if b['block_type']=='table_cell':
            if b['table_index']==cell['table_index'] and b['row']==cell['row']:return True
        elif cell['bbox'][1]<=(b['bbox'][1]+b['bbox'][3])/2<=cell['bbox'][3]:
            overlap=max(0,min(cell['bbox'][2],b['bbox'][2])-max(cell['bbox'][0],b['bbox'][0]))
            if overlap>=.5*(cell['bbox'][2]-cell['bbox'][0]):return True
    return False

def source_candidates(event,field,doc,require_scope=True):
    if field not in HOLDINGS:return []
    bs=blocks(doc);selected=[bs[i] for i in event['evidence'][field]['block_ids'] if i in bs];out=[]
    for cell in bs.values():
        if cell['block_type']!='table_cell' or not numeric(cell):continue
        if require_scope and not scope_matches(cell,selected):continue
        if section_at(doc,cell['page'],cell['bbox'][1])=='更正前' or temporal_at(doc,cell['page'],cell['bbox'][1])=='historical_trade':continue
        local=[b for b in bs.values() if b['block_type']=='table_cell' and b['page']==cell['page'] and b['table_index']==cell['table_index']]
        identity=row_identity(cell,event,local)
        # Legal names and the same table's registered short form are often
        # split by PDF extraction (e.g. “京基集团有限公司”/“京基集团”).
        # Accept only an exact legal-suffix reduction in the subject column;
        # never use a fuzzy neighbouring name.
        if not identity:
            subject=norm(event.get('subject_name') or '')
            def short_name(s):
                return re.sub(r'(?:股份有限公司|有限公司)$','',s)
            rows=[b for b in local if b.get('column')==1 and b['bbox'][1] <= (cell['bbox'][1]+cell['bbox'][3])/2 <= b['bbox'][3] and short_name(norm(b['text']))==short_name(subject)]
            heads=[h for h in local if norm(h['text']) in ('姓名','股东名称','持股主体名称','股东姓名')]
            if len(rows)==1 and len(heads)==1: identity=rows+heads
        headers=holding_headers(field,cell,local)
        if not identity or not headers:continue
        value=value_of(cell,headers,field)
        if value is None:continue
        out.append({'value':value,'cell':cell,'refs':list({b['block_id']:b for b in [cell]+headers+identity}.values())})
    return out

def same_value(payload,doc,kind):
    fixed=copy.deepcopy(payload);changes=[];pending=[]
    if kind!='equity':return fixed,changes,pending
    for e in fixed['events']:
        for field in HOLDINGS:
            if e[field] is None:continue
            candidates=[c for c in source_candidates(e,field,doc) if c['value']==Decimal(str(e[field]))]
            if len(candidates)!=1:
                pending.append({'record_id':e['record_id'],'field':field,'candidate_count':len(candidates),'reason':'同页表格范围、独立主体、前后列和相同规范值不能唯一对应；不填值或自动引用'})
                continue
            c=candidates[0];ids=[b['block_id'] for b in c['refs']]
            if ids==e['evidence'][field]['block_ids']:continue
            before=copy.deepcopy(e['evidence'][field]);reason=e['null_reasons'][field];value=e[field]
            set_field(e,field,value,c['refs']);e['null_reasons'][field]=reason
            e['evidence'][field]['status']='唯一同值持股单元格引用修复；业务值不变'
            changes.append({'record_id':e['record_id'],'field':field,'value':value,'before':before,'after':copy.deepcopy(e['evidence'][field]),
                'business_value_unchanged':True,'candidate_count':1,'method':VERSION,'reason':'原引用几何范围内的独立主体行、前后分组表头和数字单位唯一对应；不引用累计行或整行多数字'})
    return fixed,changes,pending

def check(payload,doc,kind):
    out=previous_check(payload,doc,kind)
    if kind=='equity':
        bs=blocks(doc)
        for e in payload['events']:
            for f in HOLDINGS:
                if e[f] is None:continue
                chosen=e['evidence'][f]['block_ids']
                cs=[c for c in source_candidates(e,f,doc) if c['value']==Decimal(str(e[f])) and {b['block_id'] for b in c['refs']}.issubset(chosen)]
                # Stronger constraints only for source refs in a recoverable holdings table.
                if source_candidates(e,f,doc) and len(cs)!=1:out['errors'].append(f'{e["record_id"]}/{f}: 缺少唯一主体数据格、前后表头与单位证据')
                for i in chosen:
                    b=bs.get(i)
                    if not b or b['block_type']!='table_cell' or not numeric(b):continue
                    local=[x for x in bs.values() if x['block_type']=='table_cell' and x['page']==b['page'] and x['table_index']==b['table_index']]
                    if holding_headers(f,b,local) and not row_identity(b,e,local):
                        subj=norm(e.get('subject_name') or '')
                        suffix=lambda s:re.sub(r'(?:股份有限公司|有限公司)$','',norm(s))
                        alias_row=any(x.get('column')==1 and x['bbox'][1] <= (b['bbox'][1]+b['bbox'][3])/2 <= x['bbox'][3] and suffix(x['text'])==suffix(subj) for x in local)
                        if not alias_row:out['errors'].append(f'{e["record_id"]}/{f}: 数字行主体不是事件的独立主体，累计或其他主体不能替代')
    out['errors']=list(dict.fromkeys(out['errors']));out['valid']=not out['errors'];return out

def combine(d,doc,parts,audits):
    from .source_chunks import merge
    from .model_coverage import coverage
    diagnostic=copy.deepcopy(audits);selected,excluded=consolidate(audits,doc,parts)
    for a in selected:a['reference_repaired_validation']=check(a['reference_repaired_payload'],doc,d['doc_type'])
    cv=coverage(doc,d['doc_type'],parts,selected);result=copy.deepcopy(d);payload=None;trace=[]
    errors=[f'第{a["part"]}块：{err}' for a in selected for err in a['reference_repaired_validation']['errors']]
    if not errors:
        try:
            payload,trace=merge([(a['reference_repaired_payload'],a['source_trace']) for a in selected]);errors+=check(payload,doc,d['doc_type'])['errors']
        except ValueError as exc:errors.append(str(exc))
    errors+=cv['errors']
    result.update(version='1.4.18',part_audits=selected,diagnostic_before_consolidation=diagnostic,
        excluded_shared_clause_candidates=excluded,payload=payload,source_trace=trace,coverage=cv,
        validation={'valid':not errors,'errors':errors,'review_flags':list(dict.fromkeys(f for a in selected for f in a['reference_repaired_validation'].get('review_flags',[])))},
        status='checks_passed_pending_business_review' if not errors else 'validation_failed',business_quality_accepted=False,independent_accuracy=False)
    return result
