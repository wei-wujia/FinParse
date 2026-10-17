"""Same-value, uniquely supported reference repair; no answer or label input."""
import copy,re
from .common import FIELDS
from .evidence_audit import value_supported,compact

def blockmap(doc):return {b['block_id']:b for p in doc['pages'] for b in p['blocks']}
def semantic_expected(field,c,blocks):
    if c.get('expected_value') is not None:return c['expected_value']
    data=compact(''.join(blocks[i]['text'] for i in c.get('data_ids',[])))
    header=compact(''.join(blocks[i]['text'] for i in c.get('header_ids',[])))
    if field=='is_supplementary_pledge':return True if data=='是' else False if data=='否' else None
    if field in ('pledge_start_date_kind','pledge_end_date_kind'):
        if re.search(r'9999[年./-]',data):return '无效日期'
        from baseline_v111 import date_parts
        return date_parts(data)[2] if data.strip() else None
    if field=='is_extension':return True if re.search('延期|展期',header) else None
    if field=='event_type':
        section=compact(''.join(blocks[i]['text'] for i in c.get('section_ids',[])))
        if re.search('延期|展期',header):return '质押展期或延期购回'
        if '解除' in header:return '解除质押'
        if '补充质押' in section:return '补充质押'
        if '本次质押数量' in header:return '新增质押'
    if field=='shareholder_role':
        subject=c.get('subject','')
        prose=sorted([blocks[i] for i in c['block_ids'] if blocks[i].get('block_type')!='table_cell'],key=lambda b:(b['page'],b.get('bbox',[0,0])[1]))
        text=compact(''.join(b['text'] for b in prose))
        clauses=[s for s in re.split('[，,。；;]',text) if subject and subject in s and not re.search('非控股|不是控股|并非|不属于',s)]
        control=any('控股股东' in s for s in clauses);actual=any('实际控制人' in s for s in clauses)
        if control and actual:return '控股股东及实际控制人'
        if control:return '控股股东'
        if actual:return '实际控制人'
    return None

def support(field,value,candidate,blocks):
    ids=candidate['block_ids'];text='\n'.join(blocks[i]['text'] for i in ids)
    if value is None:return False
    expected=semantic_expected(field,candidate,blocks)
    if expected is not None:return value==expected
    if field=='is_supplementary_pledge':
        data=compact(''.join(blocks[i]['text'] for i in candidate.get('data_ids',[])))
        return (data=='是' and value is True) or (data=='否' and value is False)
    if field in ('pledge_start_date_kind','pledge_end_date_kind'):
        from baseline_v111 import date_parts
        data=''.join(blocks[i]['text'] for i in candidate.get('data_ids',[]))
        return date_parts(data)[2]==value and bool(data.strip())
    if field=='is_extension':
        header=''.join(blocks[i]['text'] for i in candidate.get('header_ids',[]))
        return (bool(re.search('延期|展期',header)) and value is True) or (value is False and bool(re.search(r'(?:不涉及|未|不|无)(?:展期|延期)',compact(text))))
    if field=='event_type':
        header=compact(''.join(blocks[i]['text'] for i in candidate.get('header_ids',[])))
        if re.search('延期|展期',header):return value=='质押展期或延期购回'
        if '解除' in header:return value=='解除质押'
        # Supplementary needs explicit section, not merely the word 质押.
        if any('补充质押情况' in compact(blocks[i]['text']) for i in ids):return value=='补充质押'
        if '本次质押数量' in header:return value=='新增质押'
        return False
    if field=='event_status':
        return value=='已发生' and bool(re.search('办理了|已完成|已办理|已解除|已质押',compact(text)))
    if field in ('shareholder_name','pledgee','pledge_purpose','pledge_start_date_raw','pledge_end_date_raw'):
        # Adjacent same-column cross-page pieces may form one literal value.
        data=''.join(blocks[i]['text'] for i in candidate.get('data_ids',ids))
        return compact(value) in compact(data)
    if field in ('pledge_start_date','pledge_end_date'):
        data='\n'.join(blocks[i]['text'] for i in candidate.get('data_ids',ids))
        if re.search(r'至|到.*止|实际|办理|届满|之日|完成|以.*为准',data):return False
    if isinstance(value,(int,float)) and not isinstance(value,bool):
        data='\n'.join(blocks[i]['text'] for i in candidate.get('data_ids',ids))
        headers=''.join(blocks[i]['text'] for i in candidate.get('header_ids',[]))
        units='万股' if '万股' in compact(headers) else '亿股' if '亿股' in compact(headers) else '万元' if '万元' in compact(headers) else ''
        factor=100000000 if units=='亿股' else 10000 if units in ('万股','万元') else 1
        if field in ('pledged_shares','cumulative_pledged_shares','financing_amount'):
            return value_supported(field,value/factor,data) is True
        return value_supported(field,value,data) is True
    return value_supported(field,value,text) is True

def resolve_row(event,doc):
    blocks=blockmap(doc);records=doc.get('table_structure',{}).get('transactions',[])
    explicit=[]
    for ev in event.get('evidence',{}).values():
        m=re.search(r'transaction_anchor=([^;\s]+)',ev.get('table_location',''))
        if m:explicit.append(m[1])
    matches=[r for r in records if r['anchor'] in explicit]
    if len(matches)==1:return matches[0]
    # Historical text-line anchors are resolved only by original geometric overlap.
    cited=event.get('evidence',{}).get('pledged_shares',{}).get('block_ids',[])+explicit
    matching=[]
    for row in records:
        cs=row['candidates']['pledged_shares']
        if not any(support('pledged_shares',event.get('pledged_shares'),c,blocks) for c in cs):continue
        anchor=blocks[row['anchor']]
        if event.get('shareholder_name') and row['shareholder'] and compact(event['shareholder_name'])!=row['shareholder']:continue
        if any(i in blocks and blocks[i].get('bbox') and blocks[i]['page']==anchor['page'] and
               max(blocks[i]['bbox'][1],anchor['bbox'][1])<min(blocks[i]['bbox'][3],anchor['bbox'][3]) and
               max(blocks[i]['bbox'][0],anchor['bbox'][0])<min(blocks[i]['bbox'][2],anchor['bbox'][2]) for i in cited):matching.append(row)
    return matching[0] if len(matching)==1 else None

def audit_links(payload,doc):
    """Source membership enforced even when a wrong adjacent cell repeats the number."""
    issues=[];used=[];blocks=blockmap(doc)
    for e in payload.get('events',[]):
        row=resolve_row(e,doc)
        if row is None:
            issues.append({'record_id':e.get('record_id'),'field':'transaction_anchor','outcome':'unresolved_transaction_row'});continue
        used.append(row['anchor'])
        for f in FIELDS:
            if e.get(f) is None:continue
            refs=e.get('evidence',{}).get(f,{}).get('block_ids',[])
            cs=row['candidates'].get(f,[])
            if not any(refs and set(refs)<=set(c['block_ids']) and bool(set(refs)&set(c.get('data_ids') or c['block_ids'])) for c in cs):
                issues.append({'record_id':e.get('record_id'),'field':f,'outcome':'outside_field_row_or_subject','anchor':row['anchor'],'block_ids':refs})
            elif f in ('pledged_shares','cumulative_pledged_shares','financing_amount','shareholder_holding_ratio','total_share_capital_ratio','cumulative_holding_ratio','cumulative_total_capital_ratio','pledge_start_date','pledge_end_date') and not any(support(f,e[f],c,blocks) for c in cs if set(refs)<=set(c['block_ids'])):
                issues.append({'record_id':e.get('record_id'),'field':f,'outcome':'wrong_unit_denominator_or_date','anchor':row['anchor'],'block_ids':refs})
            else:
                expectations=[semantic_expected(f,c,blocks) for c in cs if semantic_expected(f,c,blocks) is not None]
                if expectations and e[f] not in expectations:issues.append({'record_id':e.get('record_id'),'field':f,'outcome':'contradicts_explicit_business_semantics','anchor':row['anchor'],'block_ids':refs})
    if len(used)!=len(set(used)):issues.append({'field':'transaction_anchor','outcome':'duplicate_transaction_anchor'})
    if payload.get('scope_label')=='目标公告':
        missing={r['anchor'] for r in doc.get('table_structure',{}).get('transactions',[])}-set(used)
        if missing:issues.append({'field':'transaction_anchor','outcome':'missing_transaction_rows','block_ids':sorted(missing)})
    return issues

def repair(payload,doc):
    result=copy.deepcopy(payload);records=[];blocks=blockmap(doc)
    for before,event in zip(payload.get('events',[]),result.get('events',[])):
        row=resolve_row(event,doc)
        for f in FIELDS:
            value=event.get(f);ev=event.get('evidence',{}).get(f,{})
            item={'record_id':event.get('record_id'),'field':f,'value':value,'value_changed':False,'old_evidence':copy.deepcopy(ev),'status':'retained','reason':None}
            if value is None:item.update(status='null_retained',reason='不把空值或原因改为推测事实')
            elif not row:item.update(status='needs_review',reason='交易行锚点不能唯一定位')
            else:
                refs=ev.get('block_ids',[]);cs=row['candidates'][f]
                valid=[c for c in cs if support(f,value,c,blocks)]
                if len(valid)==1:
                    c=valid[0];ids=list(dict.fromkeys(c['block_ids']))
                    if refs!=ids:
                        event['evidence'][f]={'page':sorted({blocks[i]['page'] for i in ids}),'block_ids':ids,'quotes':[blocks[i]['text'] for i in ids],'table_location':'transaction_anchor='+row['anchor'],'status':'唯一合法候选、原字段值不变，自动修复引用','provenance':{'method':c['method'],'anchor':row['anchor'],'source_pages':sorted({blocks[i]['page'] for i in ids}),'structure_key':doc.get('structure_key'),'original_evidence':copy.deepcopy(ev),'value_changed':False}}
                        item.update(status='reference_repaired',reason='本行或证实合并格的唯一同值证据',new_evidence=copy.deepcopy(event['evidence'][f]))
                    else:
                        event['evidence'][f]['provenance']={'method':c['method'],'anchor':row['anchor'],'source_pages':sorted({blocks[i]['page'] for i in ids}),'structure_key':doc.get('structure_key'),'value_changed':False,'reference_changed':False}
                elif f in ('event_type','event_status','shareholder_role','is_extension','is_supplementary_pledge','pledge_start_date_kind','pledge_end_date_kind'):
                    # Semantic values cannot be certified by literal matching alone.
                    if not any(refs and set(refs)<=set(c['block_ids']) for c in cs):item.update(status='needs_review',reason='类别/身份/布尔语义须复核；不自动替换证据')
                else:item.update(status='needs_review',reason='合法候选无同值支持或不唯一；保留原值')
            records.append(item)
        # Normalize the location only when the historic row is uniquely established.
        if row:
            for ev in event.get('evidence',{}).values():
                recovery=[{'block_id':i,'source':'ocr_cell_recovery','details':copy.deepcopy(blocks[i]['provenance'])} for i in ev.get('block_ids',[]) if blocks.get(i,{}).get('source')=='ocr_cell_recovery']
                if recovery:ev.setdefault('provenance',{})['source_repairs']=recovery
                if ev.get('table_location')!='transaction_anchor='+row['anchor']:
                    ev.setdefault('provenance',{})['previous_table_location']=ev.get('table_location')
                    ev['provenance']['resolved_anchor']=row['anchor']
                ev['table_location']='transaction_anchor='+row['anchor']
            for item in records[-len(FIELDS):]:item['new_evidence']=copy.deepcopy(event.get('evidence',{}).get(item['field'],{}))
    assert all(a.get(f)==b.get(f) for a,b in zip(payload.get('events',[]),result.get('events',[])) for f in FIELDS)
    return result,records
