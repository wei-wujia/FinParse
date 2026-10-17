"""Conservative, field-level evidence audit. Never changes a predicted value."""
import re
from decimal import Decimal, InvalidOperation
from .common import FIELDS
from .source_text import norm

def compact(value):
    return norm(str(value)).replace('，',',').replace('％','%')

def value_supported(field,value,text):
    text=str(text).replace('，',',').replace('％','%')
    if value is None:return None
    if field in ('shareholder_name','pledgee','pledge_purpose','pledge_start_date_raw','pledge_end_date_raw'):
        return compact(value) in compact(text)
    if field in ('pledge_start_date','pledge_end_date'):
        try:y,m,d=map(int,value.split('-'))
        except (ValueError,AttributeError):return False
        return bool(re.search(rf'{y}\s*[年./-]\s*0?{m}\s*[月./-]\s*0?{d}(?:\s*日|\D|$)',text))
    if isinstance(value,bool):return None
    if isinstance(value,(int,float)):
        text=re.sub(r'(?<=,)\s+(?=\d)','',text)
        nums=[]
        for n in re.findall(r'(?<!\d)[+-]?\d[\d,]*(?:\.\d+)?',text):
            try:nums.append(Decimal(n.replace(',','')))
            except InvalidOperation:pass
        target=Decimal(str(value));candidates=list(nums)
        if 'ratio' in field:
            # Ratios are stored as fractions; original percentage headers may be separate cells.
            candidates=[n/100 for n in nums]
        elif field in ('pledged_shares','cumulative_pledged_shares','financing_amount'):
            if '万股' in compact(text) or (field=='financing_amount' and '万元' in compact(text)):candidates += [n*10000 for n in nums]
            if '亿股' in compact(text):candidates += [n*100000000 for n in nums]
        return any(abs(target-n)<=Decimal('0.00000001') for n in candidates)
    return None

def audit(payload,doc):
    blocks={b['block_id']:b for p in doc['pages'] for b in p['blocks']};rows=[]
    for event in payload.get('events',[]):
        for field in FIELDS:
            value=event.get(field);ev=event.get('evidence',{}).get(field,{})
            ids=ev.get('block_ids',[]);refs=[blocks[i] for i in ids if i in blocks]
            text='\n'.join(b['text'] for b in refs)
            if value is None:
                outcome='null_with_reason' if event.get('null_reasons',{}).get(field) else 'missing_null_reason'
            elif not ids or len(refs)!=len(ids):outcome='invalid_reference'
            elif set(ev.get('page',[]))!={b['page'] for b in refs}:outcome='page_mismatch'
            elif not ev.get('quotes') or any(not compact(q) or not any(compact(q) in compact(b['text']) for b in refs) for q in ev['quotes']):
                outcome='invalid_or_cross_block_quote'
            else:
                supported=value_supported(field,value,text)
                outcome='value_not_supported' if supported is False else 'semantic_review_required' if supported is None else 'literal_value_supported'
            rows.append({'record_id':event.get('record_id'),'field':field,'value':value,'outcome':outcome,
                'page':ev.get('page',[]),'block_ids':ids,'quotes':ev.get('quotes',[]),'source_text':text,
                'reason':'类别、身份优先级和布尔语义须核对上下文；字面支持不等于事实正确' if outcome=='semantic_review_required' else outcome})
    if doc.get('table_structure'):
        from .evidence_links import audit_links
        for issue in audit_links(payload,doc):
            found=next((r for r in rows if r['record_id']==issue.get('record_id') and r['field']==issue['field']),None)
            if found:found.update(outcome='invalid_field_association',association_error=issue)
            else:rows.append({**issue,'value':None,'page':[],'quotes':[],'source_text':''})
    return rows

HARD_FAILURES={'invalid_reference','page_mismatch','invalid_or_cross_block_quote','value_not_supported','missing_null_reason','invalid_field_association','unresolved_transaction_row','duplicate_transaction_anchor','missing_transaction_rows'}
