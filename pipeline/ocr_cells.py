"""Detect printed ink in empty ruled cells and attempt one bounded crop OCR.

Blank cells with no glyph-like ink are legal. No value is inherited from a
neighbour, and the original recognition remains in primary.json/raw.json.
"""
import copy,time
import cv2
import numpy as np
from .common import ROOT,read,write
from .ocr_geometry import remap_box

def missing_ink(image,result):
    # OpenCV's Windows narrow-path reader cannot open Chinese directories.
    im=cv2.imdecode(np.frombuffer(image.read_bytes(),dtype=np.uint8),cv2.IMREAD_GRAYSCALE)
    if im is None:raise ValueError('原识别图像不可读')
    found=[]
    for ti,table in enumerate(result['tables']):
        for ci,cell in enumerate(table['cells']):
            if cell['text'].strip():continue
            x0,y0,x1,y1=map(int,cell['bbox']);dx=max(3,min(8,(x1-x0)//10));dy=max(3,min(8,(y1-y0)//10))
            crop=im[max(0,y0+dy):max(0,y1-dy),max(0,x0+dx):max(0,x1-dx)]
            if not crop.size:continue
            binary=(crop<155).astype(np.uint8)
            _,_,stats,_=cv2.connectedComponentsWithStats(binary,8)
            glyphs=[s for s in stats[1:] if s[4]>=15 and s[2]>=3 and s[3]>=6 and max(s[2]/s[3],s[3]/s[2])<=8]
            if glyphs and sum(s[4] for s in glyphs)>=25:
                found.append({'table':ti,'cell':ci,'bbox':cell['bbox'],'glyph_components':len(glyphs),'ink_pixels':sum(int(s[4]) for s in glyphs)})
    return found

def refine(result,image,region,pn,rid,cfg,worker,remaining,pdfpage,target,retry=False):
    from .parser_regions import render_region
    out=copy.deepcopy(result);reviews=[]
    for issue in missing_ink(image,result):
        ti,ci=issue['table'],issue['cell'];box=remap_box(issue['bbox'],region,result['image_size']);crop=image.with_name(f'p{pn}-r{rid}-cell{ti}-{ci}-300.png');cache=target/f'p{pn}-r{rid}-cell{ti}-{ci}.json'
        item={**issue,'bbox_pdf':box,'image':crop.relative_to(ROOT).as_posix(),'status':'partial_failure'}
        try:
            if remaining()<5:raise TimeoutError('单页预算不足，未执行单元格重识别')
            render_region(pdfpage,box,cfg['high_dpi'],crop);tick=time.monotonic()
            alt=read(cache) if cache.exists() else None
            acceptable=alt is not None and bool(alt.get('lines')) and min(x['confidence'] for x in alt['lines'])>=cfg['low_confidence']
            if not acceptable:
                if alt is not None:write(cache.with_name(cache.stem+'-history-'+str(time.time_ns())+'.json'),alt)
                alt=worker.predict(crop,remaining());write(cache,alt)
            text=''.join(x['text'] for x in alt['lines']);confidence=min((x['confidence'] for x in alt['lines']),default=0)
            item.update(text=text,confidence=confidence,raw_path=alt['raw_path'],seconds=time.monotonic()-tick)
            if not text.strip() or confidence<cfg['low_confidence']:raise ValueError('有印刷字符但重识别为空或仍低置信度')
            cell=out['tables'][ti]['cells'][ci];cell.update(text=text,confidence=confidence,ocr_refined_cell=True,recovery_provenance=copy.deepcopy(item))
            item['status']='recognized'
        except Exception as exc:item['error']=f'{type(exc).__name__}: {exc}'
        reviews.append(item)
    return out,reviews
