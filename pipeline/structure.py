"""Conservative geometric continuation of a header-only table at page bottom."""
import copy
import re
import baseline_v111

def adapt(doc):
    out=copy.deepcopy(doc); links=[]
    for prev,current in zip(out['pages'],out['pages'][1:]):
        pt={}; ct={}
        for b in prev['blocks']:
            if b['block_type']=='table_cell': pt.setdefault(b['table_index'],[]).append(b)
        for b in current['blocks']:
            if b['block_type']=='table_cell': ct.setdefault(b['table_index'],[]).append(b)
        if not pt or not ct: continue
        tail=pt[max(pt)]; first=ct[min(ct)]
        # Prefer the independently verified semantic/geometry relation.
        graph=out.get('table_structure')
        if graph is not None and not any(l['previous_table']==f"p{prev['page']}t{max(pt)}" and l['table']==f"p{current['page']}t{min(ct)}" for l in graph.get('links',[])):continue
        tail=[b for b in tail if b['text'].strip()]
        if not tail or len({b['row'] for b in tail})>2 or any(re.search(r'\d',b['text']) for b in tail): continue
        head=[b for b in first if b['row']==min(x['row'] for x in first)]
        tail=sorted(tail,key=lambda b:b['column']);head=sorted(head,key=lambda b:b['column'])
        if len(head)<3: continue
        text=re.sub(r'\s+','',''.join(b['text'] for b in tail))
        if not ('股东' in text and '质押' in text): continue
        if max(b['bbox'][3] for b in tail)<prev['height']*.82: continue
        if min(b['bbox'][1] for b in head)>current['height']*.20: continue
        if graph is None:
            if len(tail)!=len(head):continue
            if any(max(abs(a['bbox'][0]/prev['width']-b['bbox'][0]/current['width']),abs(a['bbox'][2]/prev['width']-b['bbox'][2]/current['width']))>.015 for a,b in zip(tail,head)):continue
            if any(re.match(r'^\s*[一二三四五六七八九十]+[、.]',b['text']) and b['bbox'][3]<min(h['bbox'][1] for h in head) for b in current['blocks'] if b['block_type']!='table_cell'):continue
        mapped=[]
        for b in head:
            sources=[a for a in tail if b['bbox'][0]/current['width'] <= (a['bbox'][0]+a['bbox'][2])/2/prev['width'] <= b['bbox'][2]/current['width']]
            mapped.append(sorted(sources,key=lambda a:a['bbox'][1]))
        if any(not sources for sources in mapped): continue
        for sources,b in zip(mapped,head):
            b['source_block_ids']=[a['block_id'] for a in sources]+[b['block_id']]
            b['original_text']=b['text']; b['text']=''.join(a['text'] for a in sources)+b['text']; b['derived_header']=True
        links.append({'previous_page':prev['page'],'page':current['page'],'table':min(ct),
                      'header_source_ids':[b['block_id'] for b in tail+head],
                      'method':'相邻页、页底纯表头、页首表头、列数及横坐标匹配；仅组合表头，不组合交易行'})
    out['cross_page_links']=links
    return out

def extract(doc):
    adapted=adapt(doc); result=baseline_v111.extract(adapted)
    original={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    derived={b['block_id']:b for p in adapted['pages'] for b in p['blocks'] if b.get('derived_header')}
    evidence_changes=[]
    for event in result.get('events',[])+result.get('historical_events',[]):
        for field,ev in event.get('evidence',{}).items():
            if not any(k in derived for k in ev.get('block_ids',[])): continue
            ids=[]
            for k in ev['block_ids']:
                for ref in derived.get(k,{}).get('source_block_ids',[k]):
                    if ref not in ids: ids.append(ref)
            before=copy.deepcopy(ev)
            # Empty continuation cells carry geometry, but no quoted text.
            # Keep them in the cross-page relation, not one side of an ID/quote pair.
            nonempty=[k for k in ids if original[k]['text'].strip()]
            ev['block_ids']=nonempty; ev['page']=sorted({original[k]['page'] for k in nonempty})
            ev['quotes']=[original[k]['text'] for k in nonempty]
            ev['status']='跨页表头适配，原区块证据保留'
            evidence_changes.append({'record_id':event.get('record_id'),'field':field,'before':before,'after':copy.deepcopy(ev),'relation_source_ids':ids,'excluded_empty_ids':[k for k in ids if k not in nonempty],'reason':'原区块ID和逐字引文按同一非空列表生成；空白格关系单独保留，不推定业务值'})
    result['processing']['structure_adapter']='1.3.0'; result['processing']['cross_page_links']=adapted['cross_page_links']
    result['processing']['evidence_adapter_trace']=evidence_changes
    result['validation']=baseline_v111.validate(result,doc)
    return result,adapted['cross_page_links']
