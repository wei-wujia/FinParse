"""Conservative row candidates using confirmed geometry and form sections."""
import copy,re
from decimal import Decimal
from .multitype_structure import build,meaning,norm,VERSION

def extract(doc,base):
    from .multitype import blank_event,set_field
    graph=doc.get('multitype_structure')
    if not graph or graph.get('version')!=VERSION:graph=build(doc,'equity')
    blocks={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    results=[];trace=[]
    for trade in graph['transactions']:
        q=blocks[trade['anchor']];headers=[blocks[i] for i in trade['header_ids']]
        qty=[b for b in headers if meaning(b['text'])=='quantity']
        if len(qty)!=1:continue
        qty=qty[0];table=[b for b in blocks.values() if b['block_type']=='table_cell' and b['page']==q['page'] and b['table_index']==q['table_index']]
        event=blank_event('equity',q['block_id'])
        for f in ('event_type','event_status'):
            event[f]=base[f];event['evidence'][f]=copy.deepcopy(base['evidence'][f]);event['null_reasons'][f]=base['null_reasons'][f]
        subject_headers=[h for h in headers if meaning(h['text'])=='subject']
        subjects=[];method='missing';refs=[]
        if len(subject_headers)==1 and subject_headers[0]['page']==q['page']:
            h=subject_headers[0]
            # Merged cells must physically cover the quantity row midpoint.
            mid=(q['bbox'][1]+q['bbox'][3])/2
            subjects=[b for b in table if b['column']==h['column'] and b['row']>h['row'] and b['text'].strip() and not re.search('合计|总计|小计',norm(b['text'])) and (b['row']==q['row'] or b['bbox'][1]<=mid<=b['bbox'][3])]
            if len(subjects)==1:
                refs=[subjects[0],h];method='direct_row' if subjects[0]['row']==q['row'] else 'merged_bbox_coverage'
        elif not subject_headers:
            # Standard form: basic information and the trade header coexist
            # within this physical table. Never copy a neighbouring company's row.
            keys=[b for b in table if re.fullmatch(r'信息披露义务人\d*',norm(b['text'])) and b['row']<qty['row']]
            pairs=[(k,b) for k in keys for b in table if b['row']==k['row'] and b['column']>k['column'] and b['text'].strip()]
            if len(pairs)==1:subjects=[pairs[0][1]];refs=[pairs[0][1],pairs[0][0]];method='unique_form_basic_information'
            elif pairs:method='multiple_form_subjects_unallocated'
        if len(subjects)==1:set_field(event,'subject_name',subjects[0]['text'],refs)
        else:event['null_reasons']['subject_name']='交易行无可唯一关联的主体；不按相邻文字或空白继承姓名'
        if subject_headers and len(subjects)!=1:
            trace.append({'anchor':trade['anchor'],'status':'pending_subject','reason':'姓名表头存在但缺少本行或坐标覆盖证据，行保留在结构复核队列'})
            continue
        raw=q['text'];match=re.fullmatch(r'\s*([\d,]+(?:\.\d+)?)\s*',raw)
        if not match:continue
        value=Decimal(match[1].replace(',',''))*(10000 if '万股' in norm(qty['text']) else 1)
        set_field(event,'shares_raw',raw,[q,qty])
        if method=='multiple_form_subjects_unallocated':event['null_reasons']['shares']='原表数量对应多名信息披露义务人的整体变动，不能分摊到单一主体'
        elif re.search('拟|计划|不超过|上限',norm(qty['text'])) or base['event_status']=='拟发生':event['null_reasons']['shares']='计划或上限数量，不能认定实际发生股数'
        else:set_field(event,'shares',float(value),[q,qty])
        if '增持' in norm(qty['text']):set_field(event,'event_type','增持',[qty]);set_field(event,'direction','增加',[qty])
        elif '减持' in norm(qty['text']):set_field(event,'event_type','减持',[qty]);set_field(event,'direction','减少',[qty])
        dates=[k for k in table if norm(k['text'])=='权益变动时间' and k['row']<qty['row']]
        date_pairs=[(k,b) for k in dates for b in table if b['row']==k['row'] and b['column']>k['column'] and b['text'].strip()]
        if len(date_pairs)==1:set_field(event,'date_raw',date_pairs[0][1]['text'],[date_pairs[0][1],date_pairs[0][0]])
        trace.append({'event_id':event['record_id'],'anchor':trade['anchor'],'subject_method':method,'subject_sources':[b['block_id'] for b in refs],'phase':trade['phase'],'independent_row':True})
        results.append(event)
    return results,trace
