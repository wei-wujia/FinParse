"""Source-only table relationships. Original blocks and independent rows stay intact."""
import copy,re
from collections import defaultdict
from .common import fingerprint
from .source_cache import source_lookup
VERSION='v1410-geometry-1'
def norm(t):return re.sub(r'\s+','',t).replace('（','(').replace('）',')')
def numeric(t):return bool(re.fullmatch(r'[\d,.%％]+',norm(t)))
def meaning(t):
    s=norm(t)
    if '项目名称' in s or s in ('中标项目','采购项目名称'):return 'project'
    if ('合同' in s or '协议' in s) and '名称' in s:return 'project'
    if s=='公告编号':return 'notice_number'
    if any(x in s for x in ('产品名称','采购品种','产品品种','产品类别')):return 'product'
    if s in ('姓名','信息披露义务人','交易主体') or '股东' in s and ('名称' in s or '姓名' in s or s=='股东'):return 'subject'
    if re.fullmatch(r'(?:本次)?(?:增持|减持|变动)(?:公司)?(?:股票|股份)?(?:数量|股数)\((?:万|亿)?股\)',s):return 'quantity'
    if any(x in s for x in ('增持数量','减持数量','变动数量','变动股数','增持股数','减持股数','转让股数','转让数量')) and not any(x in s for x in ('前','后','累计','比例','金额')):return 'quantity'
    if '中标金额' in s or '合同金额' in s:return 'amount'
    if '招标人' in s or '招标单位' in s:return 'tenderer'
    if '中标公司' in s or '中标人' in s:return 'winner'
    if '标号' in s or '包号' in s:return 'package'
    if '前' in s and '持' in s:return 'holding_before'
    if '后' in s and '持' in s:return 'holding_after'
    if '比例' in s or '%' in s:return 'ratio'
    if any(x in s for x in ('期间','日期','时间')):return 'date'
    if '均价' in s or '价格' in s:return 'price'
    return None
def bbox(bs):return [min(b['bbox'][0] for b in bs),min(b['bbox'][1] for b in bs),max(b['bbox'][2] for b in bs),max(b['bbox'][3] for b in bs)]
@source_lookup
def section_markers(doc):
    return [b for pg in doc['pages'] for b in pg['blocks'] if b['block_type']!='table_cell' and re.fullmatch(r'(?:[（(][一二三四五六七八九十\d]+[)）])?(?:补充)?更正[前后][：:]?',norm(b['text']))]

def section_at(doc,p,y):
    markers=[b for b in section_markers(doc) if b['page']<p or b['page']==p and b['bbox'][1]<y]
    return '更正'+re.search(r'更正([前后])',norm(max(markers,key=lambda b:(b['page'],b['bbox'][1]))['text']))[1] if markers else '正文'

@source_lookup
def temporal_markers(doc):
    return [b for pg in doc['pages'] for b in pg['blocks'] if b['block_type']!='table_cell' and re.match(r'^(?:第[一二三四五六七八九十\d]+节|附表[：:]|[一二三四五六七八九十]+、)',norm(b['text'])) and not re.search(r'[.．…]{3,}',b['text'])]

def temporal_at(doc,p,y):
    headings=[b for b in temporal_markers(doc) if b['page']<p or b['page']==p and b['bbox'][1]<y]
    if not headings:return 'current_or_unspecified'
    text=norm(max(headings,key=lambda b:(b['page'],b['bbox'][1]))['text'])
    return 'historical_trade' if '买卖' in text and re.search(r'前[六6].*月',text) else 'current_or_unspecified'
def build(doc,kind):
    tables=[];blocks={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    for p in doc['pages']:
        ts=defaultdict(list)
        for b in p['blocks']:
            if b['block_type']=='table_cell':ts[b['table_index']].append(b)
        for ti,cs in ts.items():
            rows=defaultdict(list)
            for b in cs:rows[b['row']].append(b)
            header_rows=[r for r,bs in rows.items() if len({b['column'] for b in bs if meaning(b['text'])})>=2 and not any(numeric(b['text']) for b in bs if b['text'].strip())]
            # Detect content, not a hard-coded first-row assumption.
            hr=min(header_rows) if header_rows else None
            hs=[b for b in cs if hr is not None and b['row']==hr and b['text'].strip()]
            role='holdings' if any(meaning(b['text']) in ('holding_before','holding_after') for b in hs) else 'transaction' if any(meaning(b['text']) in ('project','product','quantity') for b in hs) else 'unknown'
            if any(meaning(b['text'])=='notice_number' for b in hs):role='disclosure_ledger'
            t={'id':f'p{p["page"]}:t{ti}','page':p['page'],'index':ti,'width':p['width'],'height':p['height'],'bbox':bbox(cs),'cells':cs,'header_row':hr,'headers':[b['block_id'] for b in hs],'effective_headers':[b['block_id'] for b in hs],'role':role,'phase':section_at(doc,p['page'],min(b['bbox'][1] for b in cs))}
            tables.append(t)
    tables.sort(key=lambda t:(t['page'],t['bbox'][1]));links=[];rejected=[]
    for a,z in zip(tables,tables[1:]):
        if z['page']!=a['page']+1:continue
        if a['bbox'][3]/a['height']<.82 or z['bbox'][1]/z['height']>.20:continue
        reason=None
        def columns(t):
            hs=[blocks[i] for i in t['headers']]
            if hs:
                hs=sorted(hs,key=lambda b:b['bbox'][0]);result={}
                for i,b in enumerate(hs):
                    left=b['bbox'][0];right=b['bbox'][2]
                    if i and 0<left-hs[i-1]['bbox'][2]<=t['width']*.015:left=hs[i-1]['bbox'][2]
                    if i+1<len(hs) and 0<hs[i+1]['bbox'][0]-right<=t['width']*.015:right=hs[i+1]['bbox'][0]
                    result[b['column']]=(left/t['width'],right/t['width'])
                return result
            total_rows={b['row'] for b in t['cells'] if re.search('合计|总计|小计',b['text'])}
            cs=[b for b in t['cells'] if b['row'] not in total_rows]
            if not cs:return {}
            first=min(b['row'] for b in cs)
            return {b['column']:(b['bbox'][0]/t['width'],b['bbox'][2]/t['width']) for b in cs if b['row']==first}
        ac=columns(a);zc=columns(z)
        mapping={}
        for c,iv in ac.items():
            matches=[j for j,w in zc.items() if max(abs(iv[0]-w[0]),abs(iv[1]-w[1]))<=.015 and max(0,min(iv[1],w[1])-max(iv[0],w[0]))/max(1e-9,max(iv[1]-iv[0],w[1]-w[0]))>=.8]
            if len(matches)!=1:reason='列边界或重叠/唯一映射不足';break
            mapping[c]=matches[0]
        if len(ac)!=len(zc) or len(set(mapping.values()))!=len(ac):reason='列数或唯一性不匹配'
        pg=next(p for p in doc['pages'] if p['page']==z['page'])
        if any(b['block_type']!='table_cell' and b['bbox'][3]<=z['bbox'][1]+2 and re.match(r'^\s*(?:[一二三四五六七八九十]+[、.．]|[（(][一二三四五六七八九十]+[)）])',b['text']) for b in pg['blocks']):reason='续页出现新章节'
        if a['phase']!=z['phase']:reason='更正前后范围不同'
        if not a['effective_headers']:reason='前表无可确认表头'
        if z['headers'] and a['role']!=z['role']:reason='交易/持股表角色冲突'
        if z['headers'] and not reason:
            for hid in a['effective_headers']:
                h=blocks[hid];local=[b for b in z['cells'] if b['block_id'] in z['headers'] and b['column']==mapping.get(h['column'])]
                if local and meaning(h['text']) and meaning(local[0]['text']) and meaning(h['text'])!=meaning(local[0]['text']):reason='表头语义冲突'
        if not z['headers'] and not reason:
            critical=[blocks[x] for x in a['effective_headers'] if meaning(blocks[x]['text']) in ('project','product','quantity')]
            if len(critical)!=1:reason='无表头续页缺少唯一关键列'
            else:
                h=critical[0];cs=[b for b in z['cells'] if b['column']==mapping.get(h['column']) and b['text'].strip()]
                open_merged=[b for b in z['cells'] if b['column']==mapping.get(h['column']) and b.get('open_continuation_edge') and b.get('provenance',{}).get('previous_page')==a['page']]
                if not cs and len(open_merged)==1 and meaning(h['text'])=='project':
                    # The project text sits in a merged cell on the preceding
                    # page; the continued empty cell has drawn-edge proof.
                    identifiers=[b for b in z['cells'] if re.fullmatch(r'施工[一二三四五六七八九十\d]+标段',norm(b['text']))]
                    amounts=[b for b in z['cells'] if numeric(b['text'])]
                    if not identifiers or not amounts:reason='开口合并格续页缺少独立标段及金额数据类型'
                elif not cs or (meaning(h['text'])=='quantity' and not all(numeric(b['text']) or norm(b['text']) in ('合计','总计','/') for b in cs)):reason='无表头续页关键列数据类型不匹配'
        if reason:rejected.append({'previous_table':a['id'],'table':z['id'],'reason':reason});continue
        measures=[{'previous_column':c,'column':j,'previous_interval':ac[c],'current_interval':zc[j],'max_boundary_delta':max(abs(ac[c][0]-zc[j][0]),abs(ac[c][1]-zc[j][1])),'overlap_ratio':max(0,min(ac[c][1],zc[j][1])-max(ac[c][0],zc[j][0]))/max(1e-9,max(ac[c][1]-ac[c][0],zc[j][1]-zc[j][0]))} for c,j in mapping.items()]
        links.append({'previous_table':a['id'],'table':z['id'],'column_map':mapping,'column_measurements':measures,'header_ids':a['effective_headers'],'method':'相邻页末首表+82%/20%边界+唯一列映射+重叠80%+边界差0.015+语义/数据类型；空白表头窄缝仅作坐标边界解释，原文字不变','merge_rows':False,'blank_data_inherited':False})
        if not z['headers']:z['effective_headers']=list(a['effective_headers']);z['role']=a['role'];z['inherited_from']=a['id']
    transactions=[];excluded_transactions=[]
    for t in tables:
        if t['role'] not in ('transaction','disclosure_ledger'):continue
        hs=[blocks[x] for x in t['effective_headers']]
        anchor_heads=[h for h in hs if meaning(h['text']) in (('project','product') if kind=='bid' else ('quantity',))]
        if len(anchor_heads)!=1:continue
        h=anchor_heads[0]
        # Header carried across pages uses physical column position, not stale row numbers.
        candidates=[h['column']] if h['page']==t['page'] and h['table_index']==t['index'] else [c for c in {b['column'] for b in t['cells']} if any(b['column']==c and b['text'].strip() and not re.search('合计|总计|小计',b['text']) and (b['bbox'][0]+b['bbox'][2])/2/t['width']>=h['bbox'][0]/next(p for p in doc['pages'] if p['page']==h['page'])['width']-.002 and (b['bbox'][0]+b['bbox'][2])/2/t['width']<=h['bbox'][2]/next(p for p in doc['pages'] if p['page']==h['page'])['width']+.002 for b in t['cells'])]
        if len(candidates)!=1:continue
        stop_row=None
        if kind=='equity' and t['header_row'] is not None:
            # A physical PDF table can contain several independent form sections.
            # End the trade run at the first non-numeric quantity-column row.
            for row_no in sorted({b['row'] for b in t['cells'] if b['row']>t['header_row']}):
                row_cells=[b for b in t['cells'] if b['row']==row_no]
                q=[b for b in row_cells if b['column']==candidates[0]]
                if any(re.search('合计|总计|小计',norm(b['text'])) for b in row_cells):stop_row=row_no;break
                if len(q)!=1 or (not numeric(q[0]['text']) and norm(q[0]['text']) not in ('/','-','—','')):stop_row=row_no;break
        for b in t['cells']:
            if stop_row is not None and b['row']>=stop_row:continue
            if b['column']!=candidates[0] or (t['header_row'] is not None and b['row']<=t['header_row']) or not b['text'].strip() or re.search('合计|总计|小计',b['text']):continue
            if kind=='equity' and not numeric(b['text']):continue
            row=[x for x in t['cells'] if x['row']==b['row']]
            if any(re.search('合计|总计|小计',norm(x['text'])) for x in row):continue
            if t['role']=='disclosure_ledger':
                notices=[x for x in hs if meaning(x['text'])=='notice_number']
                first=''.join(x['text'] for x in doc['pages'][0]['blocks'] if x['block_type']!='table_cell')
                current=re.search(r'公告编号[：:]\s*(\d{4}-\d+)',first)
                numbers=[x for x in row if notices and x['column']==notices[0]['column']]
                if not current or len(numbers)!=1 or norm(numbers[0]['text'])!=current[1]:continue
            transaction={'anchor':b['block_id'],'page':b['page'],'table':t['id'],'row':b['row'],'row_ids':[x['block_id'] for x in row],'header_ids':t['effective_headers'],'scope':'product' if meaning(h['text'])=='product' else 'project' if kind=='bid' else 'trade','independent_row':True,'phase':t['phase'],'temporal_scope':temporal_at(doc,t['page'],b['bbox'][1]) if kind=='equity' else 'current_or_unspecified'}
            reason='更正前历史版本' if t['phase']=='更正前' else '前六个月历史买卖披露，不直接认定本次权益变动' if kind=='equity' and transaction['temporal_scope']=='historical_trade' else None
            if reason:excluded_transactions.append({**transaction,'exclusion_reason':reason})
            else:transactions.append(transaction)
    graph={'version':VERSION,'kind':kind,'tables':[{k:v for k,v in t.items() if k!='cells'} for t in tables],'links':links,'rejected_links':rejected,'transactions':transactions,'excluded_transactions':excluded_transactions,'original_blocks_unchanged':True}
    graph['key']=fingerprint({'version':VERSION,'source':doc.get('source_sha256'),'tables':graph['tables'],'links':links})
    return graph
def enrich(doc,kind):
    out=copy.deepcopy(doc);out['multitype_structure']=build(out,kind);return out
