"""Read ambiguous ruled header cells independently; preserve the original OCR."""
import copy,time
from collections import defaultdict
from .common import ROOT,CONFIG,read,write,sha,fingerprint

VERSION='1.3.6-cell-header-1'

def ambiguous_cells(cells,lines):
    """Only independent visible cells; a real merged header is never split."""
    selected={}
    for line in lines:
        x0,y0,x1,y1=line['bbox'];cy=(y0+y1)/2
        hit=[c for c in cells if c.get('colspan',1)==1 and c['bbox'][1]<=cy<=c['bbox'][3]
             and max(0,min(x1,c['bbox'][2])-max(x0,c['bbox'][0]))>=.35*(c['bbox'][2]-c['bbox'][0])]
        # A box crossing two clearly ruled columns cannot safely assign its whole text.
        if len(hit)>=2:
            for c in hit:selected[c['block_id']]=c
    return list(selected.values())

def recover(doc,tables,pdf_path):
    from .parser_regions import engine_for,model_signature,render_region
    from .ocr_geometry import remap_box
    import pypdfium2 as pdfium
    repairs=[];reviews=[];cfg=copy.deepcopy(CONFIG['ocr']);cfg['dpi']=cfg['high_dpi']
    signature=None;pdf=None;worker=None;page_started={}
    try:
        for t in tables:
            cells=[b for b in t['cells'] if b['row'] in t['header_rows'] and b.get('source')=='ocr']
            if not cells:continue
            lines=[b for b in doc['pages'][t['page']-1]['blocks'] if b.get('block_type')=='text_line' and b.get('source')=='ocr']
            for cell in ambiguous_cells(cells,lines):
                if cell.get('ocr_refined_cell') and cell.get('confidence',0)>=cfg['low_confidence']:continue
                if signature is None:signature=model_signature(cfg)
                box=cell['bbox'];region=[box[0]+.3,box[1]+.3,box[2]-.3,box[3]-.3]
                key=fingerprint({'pdf':doc['source_sha256'],'page':t['page'],'box':region,'models':signature,'cfg':cfg,'code':sha(__file__)})
                folder=ROOT/'cache/header_cells'/key;cache=folder/'result.json'
                if cache.exists():result=read(cache);cache_hit=True
                else:
                    if pdf is None:pdf=pdfium.PdfDocument(pdf_path)
                    image=ROOT/'data/ocr_images/header_cells'/key/'cell-300.png'
                    render_region(pdf[t['page']-1],region,300,image)
                    worker=engine_for(cfg);worker.start()
                    page_started.setdefault(t['page'],time.monotonic())
                    spent=doc['pages'][t['page']-1].get('timings',{}).get('processing_seconds',0)
                    remaining=cfg['page_timeout_seconds']-spent-(time.monotonic()-page_started[t['page']])
                    try:
                        result=worker.predict(image,remaining);cache_hit=False
                        result['image']=image.relative_to(ROOT).as_posix();write(cache,result)
                    except Exception as exc:
                        reviews.append({'page':t['page'],'block_id':cell['block_id'],'reason':str(exc),'status':'header_crop_failed'});continue
                lines2=sorted(result['lines'],key=lambda x:(round(x['bbox'][1]/8),x['bbox'][0]))
                text=''.join(x['text'] for x in lines2).strip()
                if not text or min((x['confidence'] for x in lines2),default=0)<cfg['low_confidence']:
                    reviews.append({'page':t['page'],'block_id':cell['block_id'],'reason':'独立裁剪无文本或表头仍低置信度；不能确认续表列含义','status':'header_crop_failed','image':result.get('image'),'raw_path':result.get('raw_path')});continue
                b=copy.deepcopy(cell);b.update(block_id=cell['block_id']+'_crop300',source='ocr_cell_recovery',text=text,
                    confidence=min(x['confidence'] for x in lines2),bbox=list(region),engine=result['engine'])
                b['provenance']={'method':'可见独立格边界内300DPI重识别，原跨列OCR保留','original_block_id':cell['block_id'],
                    'original_text':cell['text'],'pdf_sha256':doc['source_sha256'],'image':result['image'],'model_signature':signature,
                    'image_sha256':sha(ROOT/result['image']),
                    'config':cfg,'cache_key':key,'cache_hit':cache_hit,'raw_path':result['raw_path'],
                    'elapsed_seconds':result['elapsed_seconds'],'recognition_lines':[dict(x,bbox=remap_box(x['bbox'],region,result['image_size'])) for x in lines2]}
                repairs.append(b)
                t['cells']=[b if x['block_id']==cell['block_id'] else x for x in t['cells']]
                for col,h in t['headers'].items():
                    if cell['block_id'] in h['ids']:
                        ids=[b['block_id'] if i==cell['block_id'] else i for i in h['ids']]
                        replacements={x['block_id']:x for x in t['cells']}
                        h['ids']=ids;h['text']=' '.join(replacements[i]['text'] for i in ids)
    finally:
        if worker is not None:worker.close()
        if pdf is not None:pdf.close()
    return repairs,reviews
