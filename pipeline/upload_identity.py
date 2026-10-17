"""Presentation metadata from issuer headers; never change document identity."""
import re
import unicodedata
from pathlib import Path
import pypdfium2 as pdfium
from .document_classifier import PDF_LOCK,classify_text
from .common import read,write

DISPLAY_FILE='data/upload-display-identities.json'

def compact(value):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',value or ''))

def header_identity(text,method):
    lines=[compact(line) for line in text.splitlines() if line.strip()]
    header='\n'.join(lines[:25])[:1800]
    header=re.split(r'[关關][于於]|本公司及|本公司董事|一[、．.]',header)[0]
    codes=set(re.findall(r'(?:证券|股票)代码[:：]?(\d{6})(?!\d)',compact(header)))
    names=set()
    for line in header.splitlines():
        names.update(re.findall(r'(?:证券|股票)简称[:：]([^:：]{1,30}?)(?=公告|证券|股票|债券|$)',line))
    names={x for x in names if not re.search(r'编号|代码|有限公司',x)}
    fulls=[line for line in header.splitlines() if re.fullmatch(r'[\u3400-\u9fffA-Za-z()（）·]{3,65}(?:股份有限公司|有限责任公司)',line)]
    title=classify_text(text).get('evidence','')
    company=next(iter(names)) if len(names)==1 else fulls[0] if not names and len(set(fulls))==1 and title else ''
    return {'company':company,'sec_code':next(iter(codes)) if len(codes)==1 else '',
            'announcement_number':next(iter(re.findall(r'公告编号[:：]([A-Za-z0-9\-－—]{3,30})',compact(header))),''),
            'method':method,'page':1,'header_evidence':header[:600],
            'conflict':len(names)>1 or len(codes)>1,'title':title}

def extract(data,filename,detected,root):
    try:
        with PDF_LOCK,pdfium.PdfDocument(data) as doc:
            page=doc[0]
            try:
                textpage=page.get_textpage()
                try:identity=header_identity(textpage.get_text_range(),'native_pdf_header')
                finally:textpage.close()
            finally:page.close()
    except Exception:
        identity=header_identity('','unavailable')
    # Reuse a response already produced by the title classifier. No OCR call.
    if not identity['company'] or not identity['sec_code']:
        record=detected.get('ocr_record')
        if record:
            target=(root/record).resolve();allowed=(root/'cache/upload-classification').resolve()
            if target.is_relative_to(allowed) and target.suffix=='.json' and target.is_file():
                lines=read(target).get('lines',[])
                lines=sorted([x for x in lines if x.get('confidence',0)>=.85],key=lambda x:(x['bbox'][1],x['bbox'][0]))
                ocr=header_identity('\n'.join(x['text'] for x in lines),'existing_title_ocr')
                if identity['sec_code'] and ocr['sec_code'] and identity['sec_code']!=ocr['sec_code']:
                    identity.update(company='',sec_code='',conflict=True)
                elif not identity['company'] and not identity['sec_code'] and not identity['conflict']:
                    identity=ocr
                elif not identity['sec_code'] and identity['company']==ocr['company'] and not ocr['conflict']:
                    identity=ocr
                elif not identity['conflict'] and ocr['sec_code']==identity['sec_code']:
                    if not identity['company']:identity.update(company=ocr['company'],method=ocr['method'])
    identity.update(source_announcement_id='',source_id_method='',source_id_verified=False)
    match=re.fullmatch(r'\d{4}-\d{2}-\d{2}_(\d{6})_([^_]+)_(.+)_(\d{8,14})(?:_[^.]+)?\.pdf',Path(filename).name,re.I)
    title=compact(detected.get('evidence') or identity['title'])
    if match and not identity['conflict'] and identity['sec_code']==match[1] and identity['company']:
        alias=compact(match[2]);company=compact(identity['company'])
        if (alias==company or alias in company) and title and title in compact(match[3]):
            identity.update(source_announcement_id=match[4],source_id_method='original_filename',source_id_verified=False)
    identity.pop('title',None)
    return identity

def overlays(root):
    path=root/DISPLAY_FILE
    return read(path) if path.is_file() else {}

def backfill(root,rows):
    identities=overlays(root)
    for row in rows:
        if row.get('origin')!='uploaded_development':continue
        data=(root/'data/pdfs'/row['filename']).read_bytes()
        detected=row.get('type_detection') or {}
        identities[row['announcement_id']]=extract(data,row.get('original_filename',''),detected,root)
    write(root/DISPLAY_FILE,identities)
    return identities
