"""Geometry-backed source sidecar. Never changes original blocks or event values."""
import copy,re
import contextvars
from contextlib import contextmanager
from collections import defaultdict
from .common import ROOT,FIELDS,write,read,sha,fingerprint,load_document

VERSION='table-source-geometry-2'
LOCAL_ONLY=contextvars.ContextVar('table_graph_local_only',default=False)

@contextmanager
def local_only():
    token=LOCAL_ONLY.set(True)
    try:yield
    finally:LOCAL_ONLY.reset(token)
def norm(s):return re.sub(r'\s+','',str(s)).replace('（','(').replace('）',')')
def number(s):return bool(re.fullmatch(r'[\d,，.\s%％]+',s.strip())) and bool(re.search(r'\d',s))
def bounds(bs):return [min(b['bbox'][0] for b in bs),min(b['bbox'][1] for b in bs),max(b['bbox'][2] for b in bs),max(b['bbox'][3] for b in bs)]
def overlap(a,b):return max(0,min(a[1],b[1])-max(a[0],b[0]))/max(1e-9,min(a[1]-a[0],b[1]-b[0]))
def header_row(bs):
    texts=[norm(b['text']) for b in bs]
    terms=('股东','数量','比例','质权','起始','到期','是否','用途','质押股','解除日','冻结')
    return sum(any(k in s for k in terms) for s in texts)>=2 and not any(number(b['text']) for b in bs)
def column_meaning(s,cumulative=False):
    s=norm(s)
    if sum(w in s for w in ('总股本','限售','补充'))>1:return 'unknown'
    if '股东' in s and ('名称' in s or s=='股东'):return 'shareholder_name'
    if '是否' in s and '控股' in s:return 'identity_composite'
    if '补充' in s:return 'is_supplementary_pledge'
    if '限售' in s or '冻结' in s or '未质押' in s:return 'restricted_or_frozen'
    if '质权' in s or '申请人' in s:return 'pledgee'
    if '用途' in s:return 'pledge_purpose'
    if '起始' in s or '开始' in s:return 'pledge_start_date'
    if '原' in s and '到期' in s:return 'original_end_date'
    if '到期' in s or '解除' in s and ('日' in s or '日期' in s):return 'pledge_end_date'
    if not cumulative and '本次' in s and ('数量' in s or '股数' in s):return 'pledged_shares'
    if cumulative:
        if ('后' in s and '质押' in s and '数量' in s) or ('累计' in s and '数量' in s):return 'cumulative_pledged_shares'
        if '前' in s and '质押' in s:return 'previous_cumulative_shares'
        if '比例' in s and '总股本' in s:return 'cumulative_total_capital_ratio'
        if '比例' in s and ('所持' in s or '持有' in s):return 'cumulative_holding_ratio'
        if '持股比例' in s:return 'ownership_ratio'
        if '持股数量' in s:return 'holding_shares'
    else:
        if '比例' in s and '总股本' in s:return 'total_share_capital_ratio'
        if '比例' in s and ('所持' in s or '持股份' in s or '占其所' in s):return 'shareholder_holding_ratio'
    return 'unknown'

def recover_edges(doc,tables,pdf):
    """Only native missing cells bounded by column geometry and both horizontal edges."""
    recovered=[];reviews=[]
    for t in tables:
        page=doc['pages'][t['page']-1]
        if not t['headers'] or any(b.get('source')=='ocr' for b in t['cells']):continue
        pp=pdf.pages[t['page']-1]
        rows=defaultdict(list)
        for b in t['cells']:rows[b['row']].append(b)
        for row,bs in list(rows.items()):
            if row in t['header_rows']:continue
            # Row bounds come from unmerged quantities/dates, not the tall name cell.
            heights=[b['bbox'][3]-b['bbox'][1] for b in bs]
            small=[b for b in bs if b['bbox'][3]-b['bbox'][1]<=min(heights)+2]
            y0,y1=min(b['bbox'][1] for b in small),max(b['bbox'][3] for b in small)
            for col,h in t['headers'].items():
                if any(b['column']==col for b in bs):continue
                if any(b['column']==col and b['row'] not in t['header_rows'] and b['bbox'][1]<=(y0+y1)/2<=b['bbox'][3] for b in t['cells']):continue
                x0,x1=h['bbox'][0],h['bbox'][2]
                # Missing interior cells may be part of a merged cell; leave them alone.
                if col not in (min(t['headers']),max(t['headers'])):continue
                edges=[e for e in pp.edges if abs(e.get('top',0)-e.get('bottom',0))<1]
                good=all(any(abs(e['top']-y)<3 and e['x0']<=x0+3 and e['x1']>=x1-3 for e in edges) for y in (y0,y1))
                if not good:
                    reviews.append({'page':t['page'],'table':t['table_index'],'row':row,'column':col,'reason':'缺少上下横线端点，边界未证实'})
                    continue
                chars=[c for c in pp.chars if x0-.2<=(c['x0']+c['x1'])/2<=x1+.2 and y0+.2<=(c['top']+c['bottom'])/2<=y1-.2]
                if not chars:continue
                from pdfplumber.utils import extract_text
                text=extract_text(chars,x_tolerance=2,y_tolerance=2).strip()
                b={'block_id':f"p{t['page']}_geometry_t{t['table_index']}_r{row}_c{col}",'page':t['page'],'block_type':'table_cell','table_index':t['table_index'],'row':row,'column':col,'bbox':[x0,y0,x1,y1],'text':text,'source':'native_geometry_recovery','confidence':None,'provenance':{'method':'PDF字符中心点＋上下横线覆盖＋表头列边界','source_pdf_sha256':doc['source_sha256'],'character_count':len(chars),'bbox':[x0,y0,x1,y1]}}
                recovered.append(b);t['cells'].append(b)
    return recovered,reviews

def build(doc,pdf_path=None):
    out=copy.deepcopy(doc);tables=[];reviews=[]
    previous_recovered={b['block_id'] for b in doc.get('table_structure',{}).get('recovered_blocks',[])}
    for p in out['pages']:p['blocks']=[b for b in p['blocks'] if b['block_id'] not in previous_recovered and b.get('source')!='ocr_cell_recovery']
    for p in out['pages']:
        groups=defaultdict(list)
        for b in p['blocks']:
            if b.get('block_type')=='table_cell' and b.get('bbox'):groups[b['table_index']].append(b)
        for ti,cells in sorted(groups.items()):
            rows=defaultdict(list)
            for b in cells:rows[b['row']].append(b)
            hr=[r for r,bs in rows.items() if header_row(bs)]
            headers={}
            for col in sorted({b['column'] for b in cells}):
                bs=[b for b in cells if b['row'] in hr and b['column']==col]
                if bs:headers[col]={'text':' '.join(b['text'] for b in sorted(bs,key=lambda b:b['row'])),'ids':[b['block_id'] for b in bs],'bbox':bounds(bs)}
            ht=norm(''.join(h['text'] for h in headers.values()))
            cumulative=any(k in ht for k in ('累计','本次质押后','本次变动后','已质押股份情况')) and not '本次质押数量' in ht
            tables.append({'id':f"p{p['page']}t{ti}",'page':p['page'],'table_index':ti,'bbox':bounds(cells),'cells':cells,'header_rows':hr,'headers':headers,'cumulative':cumulative,'width':p['width'],'height':p['height']})
    recovered=[];header_recoveries=[]
    correction_markers=[b for p in out['pages'] for b in p['blocks'] if b.get('block_type')!='table_cell' and b.get('bbox') and re.match(r'^\s*更正[前后](?:[：:]|\s*$)',b['text'])]
    for t in tables:
        preceding=sorted([b for b in correction_markers if (b['page'],b['bbox'][3])<(t['page'],t['bbox'][1])],key=lambda b:(b['page'],b['bbox'][1]))
        t['source_phase']='historical' if preceding and '更正前' in preceding[-1]['text'] else 'current'
    if pdf_path:
        from .ocr_headers import recover
        header_recoveries,rev=recover(out,tables,pdf_path);reviews+=rev
        for item in rev:
            if item.get('status')=='header_crop_failed':
                out['status']='partial_failure';page=out['pages'][item['page']-1];page['parse_status']='partial_failure'
                page.setdefault('review_flags',[]).append('必需表头裁剪识别失败：'+item['reason'])
        for b in header_recoveries:out['pages'][b['page']-1]['blocks'].append(b)
        import pdfplumber
        with pdfplumber.open(pdf_path) as pdf:recovered,rev=recover_edges(out,tables,pdf);reviews+=rev
        for b in recovered:out['pages'][b['page']-1]['blocks'].append(b)
    links=[]
    for pn in range(1,len(out['pages'])):
        prior=[t for t in tables if t['page']==pn];current=[t for t in tables if t['page']==pn+1]
        if not prior or not current:continue
        a,z=prior[-1],current[0]
        if a['bbox'][3]<a['height']*.82 or z['bbox'][1]>z['height']*.20:continue
        def cols(t):
            # A parent header spans several columns. Its envelope is not the
            # physical child column; use the narrowest observed cell, as in
            # the table geometry sidecar, without relaxing alignment limits.
            result={}
            for col in {b['column'] for b in t['cells']}:
                cell=min((b for b in t['cells'] if b['column']==col),key=lambda b:b['bbox'][2]-b['bbox'][0])
                result[col]=(cell['bbox'][0]/t['width'],cell['bbox'][2]/t['width'])
            return result
        ac,zc=cols(a),cols(z);mapping={};reject=None
        for col,interval in ac.items():
            matches=[c for c,v in zc.items() if max(abs(interval[0]-v[0]),abs(interval[1]-v[1]))<=.015 and max(0,min(interval[1],v[1])-max(interval[0],v[0]))/max(1e-9,max(interval[1]-interval[0],v[1]-v[0]))>=.8]
            if len(matches)!=1:reject='列映射不唯一或横坐标未达阈值';break
            mapping[col]=matches[0]
        if len(set(mapping.values()))!=len(mapping) or len(ac)!=len(zc):reject='列数或唯一性不匹配'
        # A new heading before current first table makes continuation unsafe.
        pp=out['pages'][pn]
        newchapter=any(b.get('block_type')!='table_cell' and b.get('bbox') and b['bbox'][3]<=z['bbox'][1]+2 and re.match(r'^\s*(?:[一二三四五六七八九十]+[、.．]|[（(][一二三四五六七八九十]+[)）])',b['text']) for b in pp['blocks'])
        if newchapter:reject='续页出现新章节'
        if a['cumulative']!=z['cumulative'] and z['headers']:reject='交易表与累计表不匹配'
        if a['source_phase']!=z['source_phase']:reject='更正前后范围不同，禁止关联'
        for c,zc1 in mapping.items():
            if c not in a['headers'] or zc1 not in z['headers']:continue
            am=column_meaning(a['headers'][c]['text'],a['cumulative']);zm=column_meaning(z['headers'][zc1]['text'],z['cumulative'])
            if am!='unknown' and zm!='unknown' and am!=zm:reject='冲突表头语义'
        if not a['headers']:reject='前表没有可确认表头'
        if not z['headers'] and not reject:
            if a['cumulative']:
                # Cumulative continuations have no transaction date. Require
                # their own typed quantity, both distinct ratio columns and
                # an explicit named row, in addition to the geometric proof.
                required=('cumulative_pledged_shares','cumulative_holding_ratio','cumulative_total_capital_ratio','shareholder_name')
                typed={m:[c for c,h in a['headers'].items() if column_meaning(h['text'],True)==m] for m in required}
                if any(len(cs)!=1 for cs in typed.values()):reject='无表头累计续页缺少唯一数量、分母或主体列'
                else:
                    valid_rows=[]
                    for row in {b['row'] for b in z['cells']}:
                        values={m:[b for b in z['cells'] if b['row']==row and b['column']==mapping[cs[0]]] for m,cs in typed.items()}
                        if any(len(bs)!=1 for bs in values.values()):continue
                        name=norm(values['shareholder_name'][0]['text'])
                        if not name or re.search('合计|总计|小计',name) or number(name):continue
                        if not re.fullmatch(r'[\d,，]+',norm(values['cumulative_pledged_shares'][0]['text'])):continue
                        # A printed percentage unit may live in the preceding
                        # page's explicit denominator header, not in each cell.
                        if not all(re.fullmatch(r'\d+(?:\.\d+)?[%％]',norm(values[m][0]['text'])) or
                                   ('%' in norm(a['headers'][typed[m][0]]['text']).replace('％','%') and
                                    re.fullmatch(r'\d+(?:\.\d+)?',norm(values[m][0]['text']))) for m in required[1:3]):continue
                        valid_rows.append(row)
                    if not valid_rows:reject='无表头累计续页缺少同一具名行的数量和双分母百分比'
            else:
                qc=[c for c,h in a['headers'].items() if column_meaning(h['text'],False)=='pledged_shares']
                if len(qc)!=1 or not any(b['column']==mapping[qc[0]] and number(b['text']) for b in z['cells']):reject='无表头续页缺少唯一交易数量类型证据'
                dc=[c for c,h in a['headers'].items() if column_meaning(h['text'],False)=='pledge_start_date']
                if not dc or not any(b['column'] in [mapping[c] for c in dc] and re.search(r'\d{4}\s*[-./年]\s*\d{1,2}',b['text']) for b in z['cells']):reject='无表头续页缺少起始日期列类型证据'
        if reject:
            reviews.append({'previous_table':a['id'],'table':z['id'],'reason':reject});continue
        original_headers=copy.deepcopy(z['headers'])
        for c,h in a['headers'].items():
            nc=mapping[c];ch=z['headers'].get(nc)
            z['headers'][nc]={'text':h['text']+(' '+ch['text'] if ch else ''),'ids':h['ids']+(ch['ids'] if ch else []),'bbox':list(zc[nc])}
        z['cumulative']=a['cumulative']
        link={'previous_table':a['id'],'table':z['id'],'pages':[pn,pn+1],'column_mapping':mapping,'proof':{'previous_bottom_fraction':a['bbox'][3]/a['height'],'current_top_fraction':z['bbox'][1]/z['height'],'edge_delta_max':max(max(abs(ac[c][0]-zc[nc][0]),abs(ac[c][1]-zc[nc][1])) for c,nc in mapping.items()),'minimum_overlap':min(max(0,min(ac[c][1],zc[nc][1])-max(ac[c][0],zc[nc][0]))/max(1e-9,max(ac[c][1]-ac[c][0],zc[nc][1]-zc[nc][0])) for c,nc in mapping.items()),'semantic_headers':True},'method':'相邻页末首表＋唯一列位置＋语义/数量类型'}
        links.append(link);z['previous_table']=a['id'];z['original_headers']=original_headers
    blockmap={b['block_id']:b for p in out['pages'] for b in p['blocks']}
    bytable={t['id']:t for t in tables}
    def candidates(t,row,col):
        bs=[b for b in t['cells'] if b['row']==row];rb=bounds(bs)
        small=min(b['bbox'][3]-b['bbox'][1] for b in bs);narrow=[b for b in bs if b['bbox'][3]-b['bbox'][1]<=small+2]
        y=(min(b['bbox'][1] for b in narrow)+max(b['bbox'][3] for b in narrow))/2
        same=[b for b in t['cells'] if b['column']==col and b['row'] not in t['header_rows'] and b['bbox'][1]-.2<=y<=b['bbox'][3]+.2]
        live=[b for b in same if b['text'].strip()]
        inherited=any(b['row']!=row for b in live)
        method='merged_cell' if inherited else 'direct_cell';ids=[b['block_id'] for b in live]
        successors=[l for l in links if l['previous_table']==t['id']]
        if successors and any(abs(b['bbox'][3]-t['bbox'][3])<=2 for b in live):
            link=successors[0];following=bytable[link['table']];nc=link['column_mapping'].get(col)
            extensions=[b for b in following['cells'] if b['column']==nc and b['row'] not in following['header_rows'] and abs(b['bbox'][1]-following['bbox'][1])<=2]
            semantic=column_meaning(t['headers'].get(col,{}).get('text',''),t['cumulative'])
            if live and extensions and semantic not in ('pledgee','pledge_purpose') and any(norm(b['text'])!=norm(a['text']) for b in extensions for a in live if b['text'].strip()):extensions=[]
            if len(extensions)==1 and (extensions[0]['bbox'][3]-extensions[0]['bbox'][1]>small+2 or any(b['bbox'][3]-b['bbox'][1]>small+2 for b in live)):
                ids += [b['block_id'] for b in extensions if b['text'].strip()];method='cross_page_merged_cell'
        # Continuation only for a visible top-edge cell, never an absent blank slot.
        if t.get('previous_table') and same and any(abs(b['bbox'][1]-t['bbox'][1])<=2 for b in same):
            prev=bytable[t['previous_table']];pc=next(c for c,v in next(l for l in links if l['table']==t['id'])['column_mapping'].items() if v==col)
            prior=[b for b in prev['cells'] if b['column']==pc and b['row'] not in prev['header_rows'] and abs(b['bbox'][3]-prev['bbox'][3])<=2 and b['text'].strip()]
            semantic=column_meaning(t['headers'].get(col,{}).get('text',''),t['cumulative'])
            if live and semantic not in ('pledgee','pledge_purpose') and any(norm(b['text'])!=norm(a['text']) for b in live for a in prior):prior=[]
            # Require a vertically merged edge cell on at least one side.
            if len(prior)==1 and (prior[0]['bbox'][3]-prior[0]['bbox'][1]>small+2 or any(b['bbox'][3]-b['bbox'][1]>small+2 for b in same)):
                ids=[prior[0]['block_id']]+ids;method='cross_page_merged_cell'
        return ids,method
    records=[];historical=[];cumulative_rows=[]
    for t in tables:
        meanings={c:column_meaning(h['text'],t['cumulative']) for c,h in t['headers'].items()}
        rows=sorted({b['row'] for b in t['cells']} - set(t['header_rows']))
        for r in rows:
            cells=[b for b in t['cells'] if b['row']==r]
            namecols=[c for c,m in meanings.items() if m=='shareholder_name'];nameids=[]
            for c in namecols:nameids+=candidates(t,r,c)[0]
            name=norm(''.join(blockmap[i]['text'] for i in nameids))
            if re.fullmatch(r'(合计|总计|小计)[:：]?',name) or any(re.fullmatch(r'(合计|总计|小计)[:：]?',norm(b['text'])) for b in cells):continue
            if t['cumulative']:
                cumulative_rows.append({'name':name,'table':t,'row':r,'meanings':meanings});continue
            quantity=[b for b in cells if meanings.get(b['column'])=='pledged_shares' and number(b['text'])]
            if len(quantity)!=1:continue
            anchor=quantity[0]['block_id'];record={'anchor':anchor,'page':t['page'],'table_id':t['id'],'row':r,'shareholder':name,'candidates':{f:[] for f in FIELDS}}
            for col,m in meanings.items():
                if m not in FIELDS:continue
                ids,method=candidates(t,r,col)
                if not ids:continue
                hs=[i for i in t['headers'][col]['ids'] if blockmap[i]['text'].strip()]
                record['candidates'][m].append({'block_ids':ids+hs,'data_ids':ids,'header_ids':hs,'method':method,'column':col})
                if m in ('pledge_start_date','pledge_end_date'):
                    for extra in (m+'_raw',m+'_kind'):record['candidates'][extra]=copy.deepcopy(record['candidates'][m])
            # Composite identity is not a fine-grained identity assertion.
            role=[]
            for col,m in meanings.items():
                if m=='identity_composite':role+=candidates(t,r,col)[0]+t['headers'][col]['ids']
            prose=[b for p in out['pages'] for b in p['blocks'] if b.get('block_type')!='table_cell' and b.get('bbox') and not any(tt['page']==p['page'] and overlap((b['bbox'][1],b['bbox'][3]),(tt['bbox'][1],tt['bbox'][3]))>.5 for tt in tables)]
            associated=[b['block_id'] for b in prose if name and name in norm(b['text']) and any(w in b['text'] for w in ('控股','实际控制','股东','质押','延期','解除'))]
            # A sentence split by line layout keeps immediate adjacent prose context.
            associated_context=list(associated)
            for i in associated:
                source=blockmap[i];same=sorted([b for b in prose if b['page']==source['page']],key=lambda b:b['bbox'][1]);idx=next(j for j,b in enumerate(same) if b['block_id']==i)
                for b in same[max(0,idx-1):idx+2]:
                    if abs(b['bbox'][1]-source['bbox'][1])<=40 and not re.match(r'^\s*[一二三四五六七八九十]+[、.．]',b['text']):associated_context.append(b['block_id'])
            associated=list(dict.fromkeys(associated_context))
            record['candidates']['shareholder_role']=[{'block_ids':list(dict.fromkeys(role+associated)),'method':'associated_subject_prose','data_ids':role,'header_ids':[],'subject':name}]
            section=[b for b in prose if b['page']==t['page'] and b['bbox'][3]<=t['bbox'][1]+2 and re.search(r'质押|延期|解除|购回',b['text'])]
            if not section and t.get('previous_table'):
                pt=bytable[t['previous_table']];section=[b for b in prose if b['page']==pt['page'] and b['bbox'][3]<=pt['bbox'][1]+2 and re.search(r'质押|延期|解除|购回',b['text'])]
            section=section[-1:]
            typeids=[quantity[0]['block_id']]+t['headers'][quantity[0]['column']]['ids']+[b['block_id'] for b in section]
            for f in ('event_type','is_extension','event_status'):
                refs=list(dict.fromkeys(typeids+associated));refs=[i for i in refs if blockmap[i]['text'].strip()]
                record['candidates'][f]=[{'block_ids':refs,'method':'transaction_header_and_subject_prose','data_ids':refs,'header_ids':t['headers'][quantity[0]['column']]['ids'],'section_ids':[b['block_id'] for b in section]}]
            (historical if t['source_phase']=='historical' else records).append(record)
    for record in records:
        matches=[c for c in cumulative_rows if c['name'] and c['name']==record['shareholder']]
        if len(matches)!=1:
            if matches:reviews.append({'anchor':record['anchor'],'reason':'同名累计行不唯一，禁止自动关联'})
            continue
        c=matches[0];t=c['table']
        for col,m in c['meanings'].items():
            ids,method=candidates(t,c['row'],col)
            if m in ('cumulative_pledged_shares','cumulative_holding_ratio','cumulative_total_capital_ratio') and ids:
                record['candidates'][m]=[{'block_ids':ids+t['headers'][col]['ids'],'data_ids':ids,'header_ids':t['headers'][col]['ids'],'method':'same_shareholder_cumulative_row','column':col,'subject':record['shareholder']}]
            if m=='ownership_ratio' and ids:
                record['candidates']['shareholder_role'][0]['block_ids']+=ids+t['headers'][col]['ids']
                record['candidates']['shareholder_role'][0]['ownership_ratio_data_ids']=ids
    from .source_business import role_proofs
    for record in records:
        proofs=role_proofs(record['shareholder'],out,'pledge')
        record['candidates']['shareholder_role']=[{'block_ids':[b['block_id'] for b in p['refs']],'data_ids':[b['block_id'] for b in p['refs']],'header_ids':[],'method':'explicit_named_role','subject':record['shareholder'],'expected_value':p['value']} for p in proofs[:1]]
        # A re-pledge label is a current event subtype, only for the new
        # pledge table and a title explicitly stating 再质押.
        title=''.join(b['text'] for b in prose if b['page']==1 and b['bbox'][1]<out['pages'][0]['height']*.3)
        for c in record['candidates']['event_type']:
            header=norm(''.join(blockmap[i]['text'] for i in c['header_ids']))
            supplementary=record['candidates'].get('is_supplementary_pledge',[])
            confirmed=[x for x in supplementary if norm(''.join(blockmap[i]['text'] for i in x.get('data_ids',[])))=='是']
            if len(confirmed)==1 and '本次质押数' in header and '解除' not in header:
                c['expected_value']='补充质押'
                c['block_ids']=list(dict.fromkeys(c['block_ids']+confirmed[0]['block_ids']))
            if '再质押' in norm(title) and '本次质押数' in header and '解除' not in header:
                c['expected_value']='再质押'
                title_ids=[b['block_id'] for b in prose if b['page']==1 and b['bbox'][1]<out['pages'][0]['height']*.3 and '再质押' in b['text']]
                c['block_ids']=list(dict.fromkeys(c['block_ids']+title_ids))
    graph={'version':VERSION,'source_sha256':out.get('source_sha256'),'original_blocks_unchanged':True,'recovered_blocks':recovered,'header_recoveries':header_recoveries,'links':links,'transactions':records,'historical_transactions':historical,'reviews':reviews,'tables':[]}
    for t in tables:
        item={k:v for k,v in t.items() if k not in ('cells','original_headers')}
        geometry=[]
        intervals={}
        for col in {b['column'] for b in t['cells']}:
            narrow=min((b for b in t['cells'] if b['column']==col),key=lambda b:b['bbox'][2]-b['bbox'][0]);intervals[col]=(narrow['bbox'][0],narrow['bbox'][2])
        for b in t['cells']:
            covered=[]
            for row in sorted({x['row'] for x in t['cells']}):
                peers=[x for x in t['cells'] if x['row']==row]
                shortest=min(x['bbox'][3]-x['bbox'][1] for x in peers)
                narrow=[x for x in peers if x['bbox'][3]-x['bbox'][1]<=shortest+2]
                mid=(min(x['bbox'][1] for x in narrow)+max(x['bbox'][3] for x in narrow))/2
                if b['bbox'][1]<=mid<=b['bbox'][3]:covered.append(row)
            covered_cols=[c for c,v in intervals.items() if b['bbox'][0]<=(v[0]+v[1])/2<=b['bbox'][2]]
            geometry.append({'block_id':b['block_id'],'bbox':b['bbox'],'row':b['row'],'column':b['column'],'covered_rows':covered,'rowspan':len(covered),'covered_columns':covered_cols,'colspan':len(covered_cols),'proof':'坐标覆盖独立行中心及细列中心；不靠空白推断'})
        item['cell_geometry']=geometry;graph['tables'].append(item)
    graph['key']=structure_key(doc)
    out['table_structure']=graph;out['structure_key']=graph['key']
    return out,graph

def structure_key(doc):
    from pathlib import Path
    from .common import CONFIG
    from .parser_regions import model_signature
    # A parser key identifies inputs, not whether this particular attempt lost
    # a region. A successful graph must never replace a later partial attempt.
    state=[{'page':p['page'],'status':p.get('parse_status'),'blocks':p['blocks'],
            'regions':[{'region_id':r['region_id'],'status':r['status'],'number_reviews':r.get('number_reviews',[]),'cell_issues':r.get('cell_issues',[]),'empty_cell_reviews':r.get('empty_cell_reviews',[])} for r in p.get('regions',[])]} for p in doc['pages']]
    return fingerprint({'parser':doc.get('parser_key'),'source_state':state,'pdf':doc.get('source_sha256'),'code':sha(__file__),'business_sources':sha(Path(__file__).with_name('source_business.py')),'source_text':sha(Path(__file__).with_name('source_text.py')),'source_semantics':sha(Path(__file__).with_name('semantic_sources.py')),'aliases':sha(Path(__file__).with_name('equity_sources.py')),'native_recovery_code':sha(Path(__file__).with_name('native_cells.py')),'header_code':sha(Path(__file__).with_name('ocr_headers.py')),'ocr_worker_code':sha(Path(__file__).with_name('ocr_worker.py')),'ocr_config':CONFIG['ocr'],'weights':model_signature(CONFIG['ocr']),'version':VERSION})

def enrich(doc):
    if LOCAL_ONLY.get():
        # Repair operations must not reuse a sidecar produced with different
        # source-recovery settings, or start OCR to refresh it.
        out,graph=build(doc);out['structure_cache_hit']=False;return out
    expected=structure_key(doc)
    if doc.get('table_structure',{}).get('version')==VERSION and doc.get('structure_key')==expected:return doc
    _,path=load_document(doc['document']['announcement_id'])
    key=expected
    cache=ROOT/'cache/table_graph'/key/'parsed.json'
    if cache.exists():
        out=read(cache);out['structure_cache_hit']=True
        for key in ('cache_hit','elapsed_seconds','created_at','status','reliability'): 
            if key in doc:out[key]=copy.deepcopy(doc[key])
        for current,page in zip(doc['pages'],out['pages']):
            for key in ('regions','timings','parse_status','native_ocr_conflicts'):
                if key in current:page[key]=copy.deepcopy(current[key])
            page['review_flags']=list(dict.fromkeys(current.get('review_flags',[])+page.get('review_flags',[])))
        return out
    out,graph=build(doc,None if LOCAL_ONLY.get() else path);out['structure_cache_hit']=False
    if not LOCAL_ONLY.get():write(cache,out)
    return out
