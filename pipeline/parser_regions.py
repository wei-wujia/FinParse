"""Native-first PDF parsing; only missing regions use isolated CPU OCR."""
import copy
from functools import lru_cache
import re
import threading
import time
import pdfplumber
import pypdfium2 as pdfium
from .common import ROOT,CONFIG,read,write,sha,fingerprint,now,load_document
from .ocr_process import OCRProcess,OCRFailure
from .ocr_geometry import remap_box,is_key_number
from .ocr_config import validate
import extract_pipeline as baseline_parser

_ENGINE=None
_ENGINE_KEY=None
_LOCK=threading.RLock()

def close_engine():
    global _ENGINE,_ENGINE_KEY
    if _ENGINE is not None:_ENGINE.close()
    _ENGINE=None;_ENGINE_KEY=None

def engine_for(cfg):
    global _ENGINE,_ENGINE_KEY
    validate(cfg)
    key=fingerprint(cfg)
    if _ENGINE_KEY!=key:close_engine();_ENGINE=OCRProcess(cfg);_ENGINE_KEY=key
    return _ENGINE

def recognize_image(image,cfg):
    """Share the bounded local OCR worker with upload title recognition."""
    with _LOCK:
        return engine_for(cfg).predict(image,cfg['page_timeout_seconds'])

@lru_cache(maxsize=256)
def _file_hash(path,size,mtime):return sha(path)

def model_signature(cfg):
    validate(cfg)
    paths={ROOT/p for p in cfg['models'].values()}
    return fingerprint([(str(p.relative_to(ROOT)),_file_hash(str(p),p.stat().st_size,p.stat().st_mtime_ns)) for p in sorted(paths)])

def overlap(a,b):
    area=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return area/max(1,min((a[2]-a[0])*(a[3]-a[1]),(b[2]-b[0])*(b[3]-b[1])))

def regions_for(page,original,cfg):
    text=page['text'];w,h=page['width'],page['height']
    if len(text.strip())<cfg['min_page_chars'] or (text.count('\ufffd')+text.count('(cid:'))/max(len(text),1)>cfg['bad_char_ratio']:
        return [{'bbox':[0,0,w,h],'reason':'空文本、文字过少或乱码','whole_page':True}]
    candidates=[]
    for img in original.images:
        box=[max(0,img['x0']),max(0,img['top']),min(w,img['x1']),min(h,img['bottom'])]
        area=(box[2]-box[0])*(box[3]-box[1])
        # Small embedded numeric/table images matter too. Ignore only tiny icons.
        if area<144 or min(box[2]-box[0],box[3]-box[1])<8:continue
        table_hit=any(b.get('block_type')=='table_cell' and overlap(box,b['bbox'])>.1 for b in page['blocks'])
        label_hit=any(b.get('block_type')=='text_line' and abs((b['bbox'][1]+b['bbox'][3])/2-(box[1]+box[3])/2)<max(12,(box[3]-box[1])/2) and re.search('证券代码|股数|金额|数量|比例|起始日|到期日',b['text']) for b in page['blocks'])
        if box[3]<h*.20 and area/(w*h)<.03 and not table_hit and not label_hit:
            page.setdefault('excluded_image_regions',[]).append({'bbox':box,'reason':'页眉小图形不在表格或数字字段标签范围；仅登记原图，不当必需OCR区域','required':False})
            continue
        covered=[c for c in original.chars if box[0]<=c['x0']<=box[2] and box[1]<=c['top']<=box[3]]
        if len(covered)<cfg['max_image_text_chars']:candidates.append({'bbox':box,'reason':'图片区域缺少文字覆盖','whole_page':False})
    kept=[]
    for r in sorted(candidates,key=lambda r:-(r['bbox'][2]-r['bbox'][0])*(r['bbox'][3]-r['bbox'][1])):
        if not any(overlap(r['bbox'],a['bbox'])>.95 for a in kept):kept.append(r)
    return sorted(kept,key=lambda r:(r['bbox'][1],r['bbox'][0]))

def render_region(pdfpage,region,dpi,path):
    image=pdfpage.render(scale=dpi/72).to_pil();crop=image.crop(tuple(round(v*dpi/72) for v in region))
    path.parent.mkdir(parents=True,exist_ok=True);crop.save(path);size=list(crop.size);image.close();crop.close();return size

def normalize(result,page,region,rid,table_offset):
    prefix=f'p{page}_r{rid}_ocr';blocks=[]
    common={'page':page,'source':'ocr','engine':result['engine'],'engine_version':result['versions'],'region_id':rid}
    for line in result['lines']:
        blocks.append({**common,'block_id':f"{prefix}_line_{line['line_index']+1}",'block_type':'text_line',
            'text':line['text'],'bbox':remap_box(line['bbox'],region,result['image_size']),'confidence':line['confidence'],**{k:line[k] for k in ('layout_kind','decorative_number') if k in line}})
    for ti,table in enumerate(result['tables'],table_offset+1):
        for cell in table['cells']:
            blocks.append({**common,'block_id':f"{prefix}_table_{ti}_row_{cell['row']}_cell_{cell['column']}",
                'block_type':'table_cell','table_index':ti,**{k:cell[k] for k in ('row','column','rowspan','colspan','text','confidence')},
                'bbox':remap_box(cell['bbox'],region,result['image_size']),'bbox_precision':cell.get('bbox_precision','cell'),'structure_method':table['method'],
                **{k:cell[k] for k in ('ocr_refined_cell','recovery_provenance','repair_provenance','deskew_bbox') if k in cell}})
    return blocks

def merge_native(native,recognized):
    kept=[];conflicts=[];compact=lambda t:re.sub(r'\s+','',t)
    for b in recognized:
        matches=[a for a in native if a['block_type']==b['block_type'] and overlap(a['bbox'],b['bbox'])>.65]
        if matches:
            if not any(compact(a['text'])==compact(b['text']) for a in matches):conflicts.append({'native_ids':[a['block_id'] for a in matches],'ocr_candidate':b,'status':'待复核'})
        else:kept.append(b)
    return native+kept,conflicts

def associate_headers(doc):
    links=[]
    for previous,current in zip(doc['pages'],doc['pages'][1:]):
        before=[b for b in previous['blocks'] if b['block_type']=='table_cell'];after=[b for b in current['blocks'] if b['block_type']=='table_cell']
        if not before or not after:continue
        tail=sorted([b for b in before if b['table_index']==max(x['table_index'] for x in before) and b['row']==1],key=lambda b:b['column'])
        head=sorted([b for b in after if b['table_index']==min(x['table_index'] for x in after) and b['row']==1],key=lambda b:b['column'])
        words=''.join(b['text'] for b in tail)
        last_cells=[b for b in before if b['table_index']==max(x['table_index'] for x in before)]
        first_cells=[b for b in after if b['table_index']==min(x['table_index'] for x in after)]
        if tail and head and '股东' in words and ('质押' in words or '解除' in words):
            centers=[(b['bbox'][0]+b['bbox'][2])/2/previous['width'] for b in tail]
            aligned=sum(any(abs((b['bbox'][0]+b['bbox'][2])/2/current['width']-x)<.025 for x in centers) for b in head)
            if (max(b['bbox'][3] for b in last_cells)>previous['height']*.82 and
                min(b['bbox'][1] for b in first_cells)<current['height']*.2 and aligned>=max(3,len(head)*.7)):
                blanks=[b for b in first_cells if not b['text'].strip()]
                for b in blanks:
                    b['empty_cell_interpretation']='unresolved_cross_page_continuation'
                    b['previous_header_ids']=[x['block_id'] for x in tail]
                if blanks:
                    current.setdefault('review_flags',[]).append('续表空白单元格可能延续前页合并内容，不能据此判定未披露')
                    current['unresolved_continuation_cells']=[b['block_id'] for b in blanks]
        if not tail or not head or not ('股东' in words and ('质押' in words or '解除' in words)) or len(tail)!=len(head):continue
        if min(b['bbox'][1] for b in tail)<previous['height']*.65 or max(b['bbox'][3] for b in head)>current['height']*.4:continue
        if any(abs((a['bbox'][0]+a['bbox'][2])/2/previous['width']-(b['bbox'][0]+b['bbox'][2])/2/current['width'])>.025 for a,b in zip(tail,head)):continue
        current['candidate_previous_header']=[b['block_id'] for b in tail]
        links.append({'previous_page':previous['page'],'page':current['page'],'previous_header_ids':[b['block_id'] for b in tail],
            'current_header_ids':[b['block_id'] for b in head],'status':'表头语义及列位置匹配；仅关联，不合并交易行或填日期'})
    doc['cross_page_header_candidates']=links

def parse(aid,use_ocr=True,progress=lambda message:None,*,retry_pages=None,cache_namespace=None):
    with _LOCK:return _parse(aid,use_ocr,progress,retry_pages,cache_namespace)

def _parse(aid,use_ocr,progress,retry_pages,namespace):
    cfg=copy.deepcopy(CONFIG['ocr']);validate(cfg)
    meta,path=load_document(aid)
    codes={p:sha(ROOT/'pipeline'/p) for p in ('parser_regions.py','ocr_process.py','ocr_worker.py','ocr_geometry.py','ocr_structure_v167.py','ocr_structure_v169.py','ocr_layout.py','ocr_config.py','reliability.py','ocr_cells.py')}
    key=fingerprint({'pdf':sha(path),'ocr':use_ocr,'config':cfg,'code':codes,'weights':model_signature(cfg),
        'baseline':sha(ROOT/'frozen_baseline/extract_pipeline.py'),'namespace':namespace or cfg['cache_namespace']})
    target=ROOT/'cache/v133'/key;target.mkdir(parents=True,exist_ok=True)
    if retry_pages is not None and (not isinstance(retry_pages,list) or not retry_pages or any(type(p)!=int or p<1 for p in retry_pages)):raise ValueError('无效重试页码')
    if (target/'document.json').exists() and retry_pages is None:
        doc=read(target/'document.json');doc['cache_hit']=True
        for p in doc['pages']:
            for r in p.get('regions',[]):r['cache_hit']=True
        progress('命中本版完整解析缓存');return doc
    start=time.monotonic();progress('解析 PDF 原生文字与表格');doc=baseline_parser.parse_pdf(path);doc['document']=meta
    if retry_pages is not None and any(type(p)!=int or p<1 or p>len(doc['pages']) for p in retry_pages):raise ValueError('无效重试页码')
    doc.update(schema_version='1.3.3',parser_key=key,source_sha256=sha(path),created_at=now(),cache_hit=False,
        effective_ocr_config=cfg,model_signature=model_signature(cfg),status='running')
    with pdfium.PdfDocument(str(path)) as pdf,pdfplumber.open(path) as source:
        for page,original in zip(doc['pages'],source.pages):
            pn=page['page'];regions=regions_for(page,original,cfg)
            page.update(regions=[],review_flags=[],ocr_reasons=[r['reason'] for r in regions],image=f'data/pages/{aid}/p-{pn}.png')
            if not (ROOT/page['image']).exists():render_region(pdf[pn-1],[0,0,page['width'],page['height']],180,ROOT/page['image'])
            for b in page['blocks']:b.update(source='native',confidence=None,engine='pdfplumber',engine_version='0.11.10')
            page['native_blocks']=copy.deepcopy(page['blocks']);offset=max((b.get('table_index',0) for b in page['blocks']),default=0)
            page['parse_status']='native' if not regions else 'ocr_required';page['timings']={'initialization_seconds':0,'processing_seconds':0};page_start=None
            for rid,region in enumerate(regions,1):
                record={**region,'region_id':rid,'status':'ocr_required','cache_hit':False,'engine':cfg['engine']};page['regions'].append(record)
                cache=target/f'p{pn}-r{rid}.json'
                if cache.exists():
                    data=read(cache);record.update(data['record'],cache_hit=True);blocks=data['blocks']
                else:
                    if not use_ocr:continue
                    if retry_pages is not None and pn not in retry_pages:record.update(status='failed',error_code='not_selected',error='本次未选择此失败页');continue
                    image=ROOT/'data/ocr_images'/aid/key/f'p{pn}-r{rid}-180.png';record['image']=image.relative_to(ROOT).as_posix()
                    render_region(pdf[pn-1],region['bbox'],cfg['dpi'],image);blocks=[]
                    try:
                        progress(f'第 {pn} 页 / 区域 {rid}：初始化或复用 OCR')
                        worker=engine_for(cfg);is_new=worker.process is None
                        init_budget=None if page_start is None else cfg['page_timeout_seconds']-(time.monotonic()-page_start)
                        ready=worker.start() if init_budget is None else worker.start(timeout=init_budget)
                        if is_new:page['timings']['initialization_seconds']+=ready['load_seconds']
                        if page_start is None:page_start=time.monotonic()
                        remaining=lambda:cfg['page_timeout_seconds']-(time.monotonic()-page_start)
                        primary=target/f'p{pn}-r{rid}.primary.json'
                        retry_primary=False
                        if primary.exists() and retry_pages is not None:
                            saved=read(primary)
                            retry_primary=not saved.get('lines') or saved.get('table_suspected',False)
                        if primary.exists() and not retry_primary:
                            result=read(primary);record['primary_cache_hit']=True
                            progress(f'第 {pn} 页 / 区域 {rid}：恢复已保存主识别，仅补缺失复识别')
                        else:
                            progress(f'第 {pn} 页 / 区域 {rid}：文字与表格识别');result=worker.predict(image,remaining())
                            if primary.exists():write(target/f'p{pn}-r{rid}.primary-history-{time.time_ns()}.json',read(primary))
                            write(primary,result)
                        from .ocr_layout import layout_context
                        result=layout_context(result,original.extract_text() or '',image)
                        record.update(raw_path=result['raw_path'],timings=result['timings'],worker_session=result['worker_session'],engine=result['engine'],versions=result['versions'],layout_assessment=result.get('layout_assessment'),decorative_numbers=[x for x in result['lines'] if x.get('decorative_number')])
                        # Save primary transcription before any optional second recognition can fail.
                        from .ocr_cells import refine
                        result,cell_reviews=refine(result,image,region['bbox'],pn,rid,cfg,worker,remaining,pdf[pn-1],target,retry_pages is not None)
                        record['empty_cell_reviews']=cell_reviews
                        blocks=normalize(result,pn,region['bbox'],rid,offset);reviews=[]
                        for li,line in enumerate(result['lines']):
                            if line.get('decorative_number') or line.get('layout_kind')=='ownership_diagram' or line['confidence']>=cfg['low_confidence'] or not is_key_number(line['text']):continue
                            if remaining()<5:reviews.append({'text':line['text'],'status':'待复核：预算不足'});continue
                            box=remap_box(line['bbox'],region['bbox'],result['image_size'])
                            box=[max(0,box[0]-3),max(0,box[1]-3),min(page['width'],box[2]+3),min(page['height'],box[3]+3)]
                            crop=image.with_name(f'p{pn}-r{rid}-number{li}-300.png');render_region(pdf[pn-1],box,cfg['high_dpi'],crop)
                            secondary=target/f'p{pn}-r{rid}-number{li}.json'
                            tick=time.monotonic()
                            alt=read(secondary) if secondary.exists() else None
                            reusable=alt is not None
                            if reusable and retry_pages is not None:
                                reusable=re.sub(r'\s+','',line['text'])==re.sub(r'\s+','',''.join(x['text'] for x in alt['lines'])) and min((x['confidence'] for x in alt['lines']),default=0)>=cfg['low_confidence']
                            if not reusable:
                                if alt is not None:write(target/f'p{pn}-r{rid}-number{li}.history-{time.time_ns()}.json',alt)
                                alt=worker.predict(crop,remaining());write(secondary,alt)
                            alt_text=''.join(x['text'] for x in alt['lines'])
                            same=re.sub(r'\s+','',line['text'])==re.sub(r'\s+','',alt_text)
                            reviews.append({'text':line['text'],'alternative':alt_text,'bbox':box,'image':crop.relative_to(ROOT).as_posix(),
                                'raw_path':alt['raw_path'],'alternative_confidence':min((x['confidence'] for x in alt['lines']),default=0),
                                'seconds':time.monotonic()-tick,'status':'两次一致，保留置信度' if same else '识别冲突，待复核'})
                        record['number_reviews']=reviews
                        from .reliability import number_issues,grid_issues
                        holes=grid_issues([b for b in blocks if b['block_type']=='text_line'],[b for b in blocks if b['block_type']=='table_cell'])
                        record['cell_issues']=holes
                        uncertain=number_issues(reviews)
                        cell_failures=[c for c in cell_reviews if c['status']!='recognized']
                        failed=not result['lines'] or result['table_suspected'] or bool(uncertain) or bool(holes) or bool(cell_failures)
                        record['status']='partial_failure' if failed else 'recognized'
                        if failed:record['error']='关键数字仍不确定' if uncertain else '表格漏格区域复识别未完成' if cell_failures else '表格文字漏格' if holes else '文字为空或疑似表格未恢复'
                        if any(b.get('bbox_precision')=='page_fallback' for b in blocks):record.update(status='partial_failure',error='单元格坐标缺失')
                        record['elapsed_seconds']=time.monotonic()-page_start
                        if record['status']=='recognized':write(cache,{'record':record,'blocks':blocks})
                    except OCRFailure as exc:record.update(status='failed',error_code=exc.code,error=str(exc),worker_session=exc.folder)
                    except Exception as exc:record.update(status='failed',error_code='parse_error',error=f'{type(exc).__name__}: {exc}')
                    if record['status']!='recognized':write(target/f'p{pn}-r{rid}.failure.json',record)
                page['blocks'],conflicts=merge_native(page['blocks'],blocks);page.setdefault('native_ocr_conflicts',[]).extend(conflicts)
                offset=max((b.get('table_index',0) for b in page['blocks']),default=0)
            if regions:
                page['parse_status']='ocr' if all(r['status']=='recognized' for r in page['regions']) else 'ocr_required' if not use_ocr else 'partial_failure'
                if page['parse_status']=='partial_failure':page['review_flags'].append('必需 OCR 区域未完整解析')
                if any(r.get('number_reviews') for r in page['regions']):page['review_flags'].append('关键数字低置信度或识别冲突，须核对原图')
                if page.get('native_ocr_conflicts'):page['review_flags'].append('原生文字与OCR冲突，保留原生值及候选')
                if any(b.get('structure_method')=='visible_ruled_grid_with_inferred_outer_border' for b in page['blocks']):
                    page['review_flags'].append('表格无外侧竖线：按可见横线端点恢复边界，需核对首末列')
                page['text']='\n'.join(b['text'] for b in sorted(page['blocks'],key=lambda b:(b['bbox'][1],b['bbox'][0])) if b['block_type']=='text_line')
            page['timings']['processing_seconds']=0 if page_start is None else round(time.monotonic()-page_start,3)
            write(target/'document.partial.json',doc);progress(f'第 {pn} 页：{page["parse_status"]}，结果已保存')
    # Preliminary loose header guesses cannot be used for inheritance. Strict
    # business table builders establish the actual relationships downstream.
    doc['cross_page_header_candidates']=[]
    doc.update(elapsed_seconds=round(time.monotonic()-start,3),status='partial_failure' if any(p['parse_status'] in ('failed','partial_failure','ocr_required') for p in doc['pages']) else 'parsed')
    from .reliability import apply
    doc=apply(doc)
    write(target/('document.json' if doc['status']=='parsed' else 'document.partial.json'),doc);return doc
