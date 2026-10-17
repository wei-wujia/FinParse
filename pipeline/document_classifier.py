"""Conservative title routing, native first and existing local OCR on ambiguity."""
import copy
import hashlib
import re
import threading
import pypdfium2 as pdfium
from .common import ROOT,CONFIG,read,write,sha,fingerprint

# PDFium's shared library is not thread safe. Upload signature rendering uses
# this same lock, so parallel uploads cannot race native PDF handles.
PDF_LOCK = threading.RLock()
RULES = {
    'pledge': r'质押|解押',
    'bid': r'中标|中选|成交确认|成交通知|成交结果|竞得|预成交|签订.{0,12}(?:工程|项目|重大|经营|采购)合同',
    'equity': r'权益变动|增持|减持|回购|股份.{0,8}转让|股权.{0,8}转让|转让.{0,8}(?:股份|股权)|持股.{0,8}变动',
}


def classify_text(text):
    """Use the title, not incidental business terms in the announcement body."""
    lines = [re.sub(r'\s+', '', s) for s in text.splitlines() if s.strip()]
    header = ''.join(lines[:40])[:1500]
    header = re.split(r'本公司及|本公司董事|保证.{0,12}(?:真实|信息)|特别提示[：:]|近日|一[、．.]', header)[0]
    titles = list(re.finditer(r'[关關][于於].{2,220}?(?:公告|报告书|法律意见书)|(?:简式|详式)权益变动报告书', header))
    titles = [m.group() for m in titles if m.start() <= 450]
    hits = sorted({kind for title in titles for kind, pattern in RULES.items() if re.search(pattern, title)})
    evidence = titles[0] if titles else ''
    unsupported = bool(re.search(
        r'(?:年度|半年度|季度)报告|业绩预告|利润分配|董事会决议|监事会决议|募集说明书|债券付息', header[:450])) and not hits
    if unsupported:
        return {'doc_type':None,'status':'unsupported','method':'native_pdf_title',
                'reason':'PDF内容不在支持范围内，目前仅支持股权质押、中标、股权变动公告',
                'evidence':evidence,'page':1}
    if len(hits) == 1:
        return {'doc_type': hits[0], 'status': 'recognized', 'method': 'native_pdf_title',
                'reason': '根据PDF首页公告标题识别，可手动更正', 'evidence': evidence, 'page': 1}
    return {'doc_type': None, 'status': 'needs_review', 'method': 'native_pdf_title',
            'reason': '标题涉及多种公告类型，请手动选择' if len(hits) > 1 else
                      '未找到可明确分类的文字标题（扫描件或其他类型），请手动选择',
            'evidence': evidence, 'page': 1 if evidence else None}


def native_title(data):
    with PDF_LOCK, pdfium.PdfDocument(data) as document:
        page = document[0]
        try:
            textpage = page.get_textpage()
            try:
                return classify_text(textpage.get_text_range())
            finally:
                textpage.close()
        finally:
            page.close()


def classify_pdf(data):
    result=native_title(data)
    if result['status']!='needs_review':return result
    # Only the first page's upper 60% is rendered at the existing standard DPI.
    # No full-document OCR, model request or additional OCR experiment.
    from .parser_regions import model_signature,recognize_image
    cfg=copy.deepcopy(CONFIG['ocr'])
    try:
        key=fingerprint({'pdf':hashlib.sha256(data).hexdigest(),'config':cfg,'models':model_signature(cfg),
                         'classifier':sha(__file__),'worker':sha(ROOT/'pipeline/ocr_worker.py')})
        folder=ROOT/'cache/upload-classification'/key
        response=folder/'title-ocr.json'
        with PDF_LOCK:
            folder.mkdir(parents=True,exist_ok=True)
            if response.exists():recognized=read(response)
            else:
                imagepath=folder/'title.png'
                with pdfium.PdfDocument(data) as document:
                    page=document[0]
                    try:
                        image=page.render(scale=cfg['dpi']/72).to_pil()
                        try:
                            crop=image.crop((0,0,image.width,round(image.height*.60)))
                            try:crop.save(imagepath)
                            finally:crop.close()
                        finally:image.close()
                    finally:page.close()
                # Release the PDF lock before acquiring the shared OCR worker.
        with _OCR_LOCK:
            if response.exists():recognized=read(response)
            else:
                recognized=recognize_image(folder/'title.png',cfg);write(response,recognized)
        lines=sorted(recognized.get('lines',[]),key=lambda x:(x['bbox'][1],x['bbox'][0]))
        text='\n'.join(x['text'] for x in lines)
        detected=classify_text(text)
        if not text.strip():
            detected.update(status='unsupported',reason='首页标题OCR未识别到可读内容，请上传包含公告内容且清晰可读的PDF')
        elif detected['status']=='needs_review' and len(re.sub(r'\s+','',text))>60 and not any(
                re.search(pattern,re.sub(r'\s+','',text)) for pattern in RULES.values()):
            detected.update(status='unsupported',reason='首页内容未发现支持的公告类型，请上传股权质押、中标或股权变动公告')
        low=any(x.get('confidence',0)<cfg['low_confidence'] for x in lines
                if (len(re.sub(r'\s+','',x['text']))>=2 and re.sub(r'\s+','',x['text']) in detected.get('evidence',''))
                or any(re.search(pattern,re.sub(r'\s+','',x['text'])) for pattern in RULES.values()))
        if low or (result.get('evidence') and detected.get('doc_type') and
                   any(re.search(pattern,result['evidence']) for kind,pattern in RULES.items() if kind!=detected['doc_type'])):
            detected={**result,'doc_type':None,'status':'needs_review','reason':'标题OCR置信度不足或与原生标题冲突，请手动确认类型'}
        detected.update(method='local_title_ocr',ocr_attempted=True,ocr_record=response.relative_to(ROOT).as_posix(),
                        sec_codes=sorted(set(re.findall(r'(?:证券代码|股票代码)[：:]?(\d{6})',re.sub(r'\s+','',text)))))
        if detected['status']=='recognized':detected['reason']='根据首页标题OCR识别，可手动更正'
        elif detected['status']=='needs_review' and not low:detected['reason']='已读取首页标题OCR，类型仍不明确，请手动选择'
        return detected
    except Exception:
        return {**result,'ocr_attempted':True,'ocr_status':'failed',
                'reason':'首页标题OCR未能完成，请手动确认类型；后续处理仍需检查解析结果'}


_OCR_LOCK=threading.RLock()
