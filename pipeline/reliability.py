"""Source geometry reliability. Findings never manufacture business values."""
import copy,re
from collections import defaultdict

VERSION='reliability-1.6.6'

def number_issues(reviews):
    return [r for r in reviews if r.get('status')!='两次一致，保留置信度' or r.get('alternative_confidence',1)<.85]

def grid_issues(lines,cells):
    """A detected glyph centre inside an empty cell is evidence of lost text.

    Empty cells alone are legal. Merged cells use geometric coverage, not row
    indexes, and duplicate transaction rows remain distinct.
    """
    issues=[]
    scalar=lambda t:re.fullmatch(r'[\d,.，%％]+',t.replace(' ','')) is not None
    outside=[]
    for line in lines:
        box=line.get('bbox');text=line.get('text','').strip()
        if not box or not scalar(text):continue
        x,y=(box[0]+box[2])/2,(box[1]+box[3])/2
        if any(c['bbox'][1]<=y<=c['bbox'][3] for c in cells) and not any(c['bbox'][0]<=x<=c['bbox'][2] and c['bbox'][1]<=y<=c['bbox'][3] for c in cells):outside.append(line)
    for line in outside:
        box=line['bbox'];y=(box[1]+box[3])/2
        peers=[v for v in outside if abs((v['bbox'][1]+v['bbox'][3])/2-y)<=max(3,(box[3]-box[1])*.6)]
        if len(peers)>=2:issues.append({'code':'uncovered_numeric_columns','line':line['text'],'bbox':box,'cells':[],'reason':'表格行高范围内至少两列数字未被单元格覆盖，可能边界截断或无框表格列丢失；保留原图，必须部分失败'})
    for line in lines:
        box=line.get('bbox');text=line.get('text','').strip()
        if not box or not text:continue
        x,y=(box[0]+box[2])/2,(box[1]+box[3])/2
        covering=[c for c in cells if c['bbox'][0]<=x<=c['bbox'][2] and c['bbox'][1]<=y<=c['bbox'][3]]
        envelope=[min(c['bbox'][0] for c in cells),min(c['bbox'][1] for c in cells),max(c['bbox'][2] for c in cells),max(c['bbox'][3] for c in cells)] if cells else None
        numeric=re.fullmatch(r'[\d,.，%％]+',text.replace(' ','')) is not None
        if not covering and numeric and envelope and envelope[0]<=x<=envelope[2] and envelope[1]<=y<=envelope[3]:
            issues.append({'code':'lost_table_row_or_cell','line':text,'bbox':box,'cells':[],'reason':'表格范围内数字行没有对应单元格，可能整行或边缘单元格遗漏；保留原图复核'})
        elif covering and numeric and any(c.get('text','').strip() for c in covering):
            cleaned=lambda t:re.sub(r'\s+|[,，]','',t).replace('％','%')
            if any(re.fullmatch(r'[\d.%]+(?:是|否)',cleaned(c.get('text',''))) for c in covering):
                issues.append({'code':'merged_number_and_boolean','line':text,'bbox':box,'cells':[c.get('block_id') for c in covering],'reason':'纯数字格混入相邻是/否值，可能列合并错误；不能按包含数字直接判通过'})
            elif not any(cleaned(text) in cleaned(c['text']) for c in covering):
                issues.append({'code':'cell_line_disagreement','line':text,'bbox':box,'cells':[c.get('block_id') for c in covering],'reason':'数字行与所在单元格文本不一致，可能列错位；不得完整成功'})
        if covering and all(not c.get('text','').strip() for c in covering):
            issues.append({'code':'lost_cell_text','line':text,'bbox':box,'cells':[c.get('block_id') for c in covering],'reason':'检测到文字中心落在空单元格内，表格文字恢复不完整'})
    return issues

def unrecovered_text_tables(lines,cells):
    """Multiple business headers plus uncovered numeric columns prove a gap.

    This detects an entirely dropped borderless table even when another table
    on the page was recovered. No value or inferred row is manufactured.
    """
    headers=[l for l in lines if re.fullmatch(r'.{0,12}(?:股东名称|股东姓名|姓名|股数|数量|比例|期间|均价|金额|质权人|起始日|到期日).{0,18}',l.get('text','').strip())]
    findings=[];seen=set()
    for h in headers:
        y=(h['bbox'][1]+h['bbox'][3])/2;height=max(3,h['bbox'][3]-h['bbox'][1])
        row=[v for v in headers if abs((v['bbox'][1]+v['bbox'][3])/2-y)<=height]
        if len(row)<3:continue
        bottom=max(v['bbox'][3] for v in row);uncovered=[]
        for line in lines:
            if not re.fullmatch(r'[\d,.，%％]+',line.get('text','').replace(' ','')):continue
            b=line['bbox'];x,ny=(b[0]+b[2])/2,(b[1]+b[3])/2
            if not bottom<ny<bottom+height*5:continue
            if not any(c['bbox'][0]<=x<=c['bbox'][2] and c['bbox'][1]<=ny<=c['bbox'][3] for c in cells):uncovered.append(line)
        if len(uncovered)>=2:
            key=tuple(sorted(v.get('block_id',str(v['bbox'])) for v in row))
            if key in seen:continue
            seen.add(key);findings.append({'code':'unrecovered_borderless_table','reason':'多列业务表头下至少两列数字没有恢复为单元格，可能整表或整行丢失；不靠全文出现数字判通过','headers':row,'uncovered_numeric_lines':uncovered})
    return findings

def inspect(doc):
    findings=[]
    for p in doc['pages']:
        pn=p['page']
        for r in p.get('regions',[]):
            if r.get('status')!='recognized':findings.append({'page':pn,'region_id':r['region_id'],'required':True,'code':r.get('error_code','region_incomplete'),'reason':r.get('error','必需区域未完整解析'),'image':r.get('image') or p.get('image')})
            elif number_issues(r.get('number_reviews',[])):
                findings.append({'page':pn,'region_id':r['region_id'],'required':True,'code':'uncertain_key_number','reason':'关键数字重识别冲突、失败或仍低置信度','image':r.get('image'),'details':number_issues(r['number_reviews'])})
        tables=defaultdict(list)
        for b in p['blocks']:
            if b.get('block_type')=='table_cell':tables[b.get('table_index')].append(b)
        # OCR lines and cell texts are from the same region and geometry.
        for cells in tables.values():
            if not any(c.get('source')=='ocr' for c in cells):continue
            lines=[b for b in p['blocks'] if b.get('source')=='ocr' and b.get('block_type')=='text_line']
            for issue in grid_issues(lines,cells):findings.append({'page':pn,'required':True,'image':p.get('image'),**issue})
        ocr_lines=[b for b in p['blocks'] if b.get('source')=='ocr' and b.get('block_type')=='text_line']
        all_ocr_cells=[b for b in p['blocks'] if b.get('source')=='ocr' and b.get('block_type')=='table_cell']
        for issue in unrecovered_text_tables(ocr_lines,all_ocr_cells):findings.append({'page':pn,'required':True,'image':p.get('image'),**issue})
        for conflict in p.get('native_ocr_conflicts',[]):
            b=conflict['ocr_candidate']
            if re.search(r'\d',b.get('text','')) and b.get('block_type')=='table_cell':
                findings.append({'page':pn,'required':True,'code':'native_ocr_number_conflict','reason':'数字单元格原生文字与OCR冲突；保留双方，不能完整成功','image':p.get('image'),'details':conflict})
        if p.get('parse_status') in ('failed','partial_failure','ocr_required') and not any(f['page']==pn and f['required'] for f in findings):
            findings.append({'page':pn,'required':True,'code':'page_incomplete','reason':'；'.join(p.get('review_flags',[])) or '页面解析未完成','image':p.get('image')})
    for g in (doc.get('table_structure',{}),doc.get('multitype_structure',{})):
        for r in g.get('reviews',[]):
            if r.get('status')=='header_crop_failed':findings.append({'page':r['page'],'required':True,'code':'header_failed','reason':r['reason'],'image':doc['pages'][r['page']-1].get('image')})
        for l in g.get('links',[]):
            proof=l.get('proof',{});measures=l.get('column_measurements',[])
            bad=(proof and (proof.get('previous_bottom_fraction',0)<.82 or proof.get('current_top_fraction',1)>.2 or proof.get('edge_delta_max',1)>.015 or proof.get('minimum_overlap',0)<.8)) or any(m['max_boundary_delta']>.015 or m['overlap_ratio']<.8 for m in measures)
            if bad:
                match=re.match(r'p(\d+)',l.get('table','p1t1'))
                findings.append({'page':int(match.group(1)) if match else 1,'required':True,'code':'invalid_continuation','reason':'跨页关系不满足几何阈值，禁止继承','details':l})
    return {'version':VERSION,'valid':not any(f['required'] for f in findings),'findings':findings,'failed_pages':sorted({f['page'] for f in findings if f['required']}),'notice':'一致识别不等于原图正确；空白格不自动填值，重复交易行不合并'}

def apply(doc):
    out=copy.deepcopy(doc);audit=inspect(out);out['reliability']=audit
    for pn in audit['failed_pages']:
        p=out['pages'][pn-1]
        if p.get('parse_status')!='ocr_required':p['parse_status']='partial_failure'
        flags=p.setdefault('review_flags',[])
        for f in audit['findings']:
            if f['page']==pn and f['reason'] not in flags:flags.append(f['reason'])
    if not audit['valid']:out['status']='partial_failure'
    return out
