"""Versioned input registry, content deduplication and sealed-source protection."""
import base64,hashlib,re,threading
from pathlib import Path
import pypdfium2 as pdfium
from .common import ROOT,read,write,sha,now
from .document_classifier import PDF_LOCK,classify_pdf
from . import operation_audit as audit
from . import upload_identity

LOCK=threading.RLock()
TYPES={'pledge':'股权质押','bid':'中标','equity':'股权变动'}
def signature(data):
    with PDF_LOCK, pdfium.PdfDocument(data) as d:
        if not 0<len(d)<=80:raise ValueError('PDF页面数必须为1到80')
        texts=[];images=[]
        for i in range(len(d)):
            p=d[i]
            try:
                text=p.get_textpage()
                try:texts.append(re.sub(r'\s+','',text.get_text_range()))
                finally:text.close()
                image=p.render(scale=160/max(p.get_size())).to_pil().convert('RGB')
                images.append(hashlib.sha256(image.tobytes()).hexdigest());image.close()
            finally:p.close()
        codes=sorted(set(re.findall(r'(?:证券代码|股票代码)[：:]?(\d{6})',texts[0])))
        return {'pages':len(d),'sec_codes':codes,'text_sha256':hashlib.sha256('|'.join(texts).encode()).hexdigest() if sum(map(len,texts))>100 else None,
                'render_sha256':hashlib.sha256('|'.join(images).encode()).hexdigest()}
def catalog(include_sealed=False,include_deleted=False):
    rows=[{**r,'doc_type':'pledge'} for r in read(ROOT/'data/manifest.json')]
    for name in ('multitype_manifest.json','uploads_manifest.json'):
        if (ROOT/'data'/name).exists():rows.extend(read(ROOT/'data'/name))
    if (ROOT/'config/工程合成样本.json').exists():rows.extend({**r,'doc_type':'pledge'} for r in read(ROOT/'config/工程合成样本.json'))
    overlays=audit.states(ROOT)
    identities=upload_identity.overlays(ROOT)
    rows=[{**r,**({'title':overlays[r['announcement_id']]['title'],
                 'title_source':overlays[r['announcement_id']]['title_source'],
                 'title_page':overlays[r['announcement_id']]['title_page']} if overlays.get(r['announcement_id'],{}).get('title') else {})}
          for r in rows if include_deleted or not overlays.get(r['announcement_id'],{}).get('removed')]
    rows=[{**r,**({'display_identity':identities[r['announcement_id']]} if r['announcement_id'] in identities else {})} for r in rows]
    if include_sealed:return rows
    effective={r['announcement_id']:r for r in read(ROOT/'config/evaluation-splits.json')['documents']}
    return [{**r,'effective_split':effective.get(r['announcement_id'],{}).get('effective_split',r['split'])} for r in rows
            if r['split'] in ('train','validation') and effective.get(r['announcement_id'],{}).get('effective_split',r['split']) in ('train','validation') and (ROOT/'data/pdfs'/r['filename']).is_file()]
def sealed_signatures():
    p=ROOT/'config/sealed_signatures.json'
    if not p.exists():raise PermissionError('封存内容防护索引缺失，禁止上传')
    return read(p)

def validation_copy(data,digest,filename,frozen,sig=None):
    """A business registration must not turn reserved validation into training.

    Exact IDs and bytes cover the complete frozen manifest. For packaged source
    PDFs, the existing native/render fingerprint also rejects re-encoded copies;
    these signatures are guard data, never model or retrieval inputs.
    """
    reserved=[r for r in frozen if r.get('legacy_split')=='validation' or r.get('effective_split')=='validation']
    if any(r['sha256'].lower()==digest or r['announcement_id'] in filename for r in reserved):
        raise PermissionError('冻结验证公告及其副本不能登记为上传业务公告')
    if sig is None:return
    for row in reserved:
        source=(ROOT/'data/pdfs'/row['filename']).resolve()
        if source.parent!=(ROOT/'data/pdfs').resolve():raise PermissionError('冻结验证来源路径不符')
        if not source.is_file():continue
        raw=source.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=row['sha256'].lower():raise PermissionError('冻结验证来源校验失败，暂停上传')
        target=ROOT/'cache/upload-boundaries'/(row['sha256'].lower()+'.json')
        cached=read(target) if target.is_file() else None
        if not cached or cached.get('version')!='native-render-boundary-1' or cached.get('sha256')!=row['sha256'].lower():
            cached={'version':'native-render-boundary-1','sha256':row['sha256'].lower(),'signature':signature(raw)};write(target,cached)
        known=cached['signature']
        if sig['render_sha256']==known['render_sha256'] or (sig.get('text_sha256') and sig['text_sha256']==known.get('text_sha256')):
            raise PermissionError('文件原文或页面与冻结验证公告相同，不能登记为上传业务公告')
def import_pdf(filename,encoded,kind='auto',*,upload_context=False,actor=None):
    if kind not in (*TYPES,'auto'):raise ValueError('请选择自动识别或支持的公告类型')
    if not filename.lower().endswith('.pdf'):raise ValueError('仅接受PDF')
    try:data=base64.b64decode(encoded,validate=True)
    except Exception as e:raise ValueError('无效文件编码') from e
    if len(data)>25*1024*1024 or not data.startswith(b'%PDF-'):raise ValueError('文件需为不超过25MB的PDF')
    digest=hashlib.sha256(data).hexdigest()
    # Every current registry contributes to the sealed denylist, including
    # newly selected bid/equity candidates. Check bytes before rendering.
    frozen=read(ROOT/'config/evaluation-splits.json')['documents']
    if upload_context:validation_copy(data,digest,filename,frozen)
    sealed_rows=[m for m in frozen if m['legacy_split']=='test_candidate' or m['effective_split']=='quarantined']
    if any(digest==m['sha256'].lower() or m['announcement_id'] in filename for m in sealed_rows):
        raise PermissionError('封存测试候选及其同内容副本禁止进入开发实验')
    try:sig=signature(data)
    except ValueError:raise
    except Exception as e:raise ValueError('无法读取PDF：文件可能损坏、加密或格式不完整，请上传可正常打开的PDF') from e
    if set(sig['sec_codes']) & {r['sec_code'] for r in sealed_rows if r.get('sec_code')}:
        raise PermissionError('上传公告的证券代码属于封存/隔离公司组，禁止开发处理')
    for s in sealed_signatures():
        if (digest==s['sha256'].lower() or sig['render_sha256']==s['render_sha256'] or
            (sig['text_sha256'] and sig['text_sha256']==s.get('text_sha256')) or s['announcement_id'] in filename):
            raise PermissionError('封存测试候选及其同内容副本禁止进入开发实验')
    if upload_context:validation_copy(data,digest,filename,frozen,sig)
    with LOCK:
        known=next((r for r in frozen if r['sha256'].lower()==digest),None)
        if known and not upload_context:
            if kind!='auto' and known['doc_type']!=kind:raise ValueError('文件已有另一公告类型登记，不静默改类')
            dest=ROOT/'data/pdfs'/known['filename']
            if not dest.exists():
                with dest.open('xb') as f:f.write(data)
            return {**known,'deduplicated':True,'source_restored_by_upload':True}
        for m in catalog(include_deleted=True):
            if upload_context and m.get('origin')!='uploaded_development':continue
            if m['sha256'].lower()==digest:
                if kind!='auto' and m['doc_type']!=kind:raise ValueError('同一PDF已登记为另一类型；请在左侧上传列表中更正')
                restored=bool(audit.states(ROOT).get(m['announcement_id'],{}).get('removed'))
                if restored:
                    if actor:
                        from .access_control import authorize_doc
                        authorize_doc(actor,m['announcement_id'],write=True)
                    audit.set_removed(m['announcement_id'],False,ROOT)
                return {**m,'deduplicated':True,'restored':restored}
        detected=classify_pdf(data)
        if set(detected.get('sec_codes',[])) & {r['sec_code'] for r in sealed_rows if r.get('sec_code')}:
            raise PermissionError('标题OCR识别的证券代码属于封存/隔离公司组，禁止开发处理')
        if detected['status']=='unsupported':raise ValueError(detected['reason'])
        if kind!='auto' and detected['doc_type'] and detected['doc_type']!=kind:
            raise ValueError(f"PDF标题识别为{TYPES[detected['doc_type']]}，与手动指定的{TYPES[kind]}不符；请选择自动识别或核对文件")
        classification=detected if kind=='auto' else {
            'doc_type':kind,'status':'confirmed','method':'manual','reason':'上传时手动指定','evidence':'','page':None}
        classification.update(revision=1,updated_at=now())
        aid='upload-'+digest[:20];dest=ROOT/'data/pdfs'/f'{aid}.pdf'
        # Immutable source storage; identical bytes never overwrite a previous source.
        if not dest.exists():
            with dest.open('xb') as f:f.write(data)
        title=announcement_title(detected)
        m={'announcement_id':aid,'filename':dest.name,'title':title or '公告标题待识别','original_filename':Path(filename).name,
           'title_source':detected.get('method') if title else 'unavailable','title_page':detected.get('page') if title else None,
           'sec_name':'上传文件','sec_code':'','split':'train','origin':'uploaded_development','doc_type':classification['doc_type'],
           'classification':classification,'classification_history':[dict(classification)],
           'type_detection':detected,
           'sha256':digest,'page_count':sig['pages'],'registered_at':now(),'content_signature':sig}
        m['display_identity']=upload_identity.extract(data,filename,detected,ROOT)
        p=ROOT/'data/uploads_manifest.json';rows=read(p) if p.exists() else [];rows.append(m);write(p,rows)
        return {**m,'deduplicated':False}


def announcement_title(detected):
    value=re.sub(r'\s+','',detected.get('evidence') or '')
    return value[:300] if value and not re.search(r'[\x00-\x1f]',value) else ''


def backfill_titles():
    """Explicit migration of upload labels; reads existing evidence before native text."""
    report=[]
    for m in catalog(include_deleted=True):
        if m.get('origin')!='uploaded_development':continue
        detected=m.get('type_detection') or m.get('classification') or {}
        if not detected:
            from .document_classifier import native_title
            detected=native_title((ROOT/'data/pdfs'/m['filename']).read_bytes())
        title=announcement_title(detected)
        audit.set_title(m['announcement_id'],title or '公告标题待识别',
                        detected.get('method') if title else 'unavailable',detected.get('page') if title else None,ROOT)
        report.append({'id':m['announcement_id'],'title':title or '公告标题待识别','source':detected.get('method'),'new_OCR':False})
    return report


def delete_document(aid):
    """Remove local uploads from the work queue without removing any evidence."""
    with LOCK:
        m=next((r for r in catalog(include_deleted=True) if r['announcement_id']==aid),None)
        if not m or m.get('origin')!='uploaded_development':raise PermissionError('只能删除本地上传；训练、验证及固定样本不可删除')
        frozen=read(ROOT/'config/evaluation-splits.json')['documents']
        if any(r['announcement_id']==aid for r in frozen):
            raise PermissionError('固定范围公告不可删除')
        ensure_idle(aid)
        audit.set_removed(aid,True,ROOT)
        return {'announcement_id':aid,'title':m['title'],'sha256':m['sha256'],'removed':True,
                'source_preserved':True,'history_preserved':True}


def ensure_idle(aid):
    for path in (ROOT/'jobs').glob('*/job.json'):
        job=read(path)
        if job['status'] in ('queued','running') and any(i['announcement_id']==aid for i in job['items']):
            raise RuntimeError('该公告正在排队或处理中，请结束任务后操作')
    for path in (ROOT/'runs').glob('*/run.json'):
        run=read(path)
        if run.get('announcement_id')==aid and run.get('status')=='running':raise RuntimeError('该公告正在处理中，请结束运行后操作')


def set_document_type(aid,kind,revision):
    """Only local uploads may be corrected; source PDFs and old runs stay intact."""
    if kind not in TYPES:raise ValueError('请选择支持的公告类型')
    with LOCK:
        p=ROOT/'data/uploads_manifest.json';rows=read(p) if p.exists() else []
        m=next((r for r in rows if r['announcement_id']==aid),None)
        if not m or m.get('origin')!='uploaded_development':
            raise PermissionError('仅可更正本地上传公告；既有样本登记保持原样')
        frozen=read(ROOT/'config/evaluation-splits.json')['documents']
        if any(r['announcement_id']==aid for r in frozen):
            raise PermissionError('固定范围登记不可通过上传入口改类')
        current=m.get('classification',{});version=current.get('revision',0)
        if type(revision)!=int or revision!=version:raise RuntimeError('类型登记已更新，请刷新后重新选择')
        if audit.states(ROOT).get(aid,{}).get('removed'):raise ValueError('公告已删除，请重新上传登记后更正')
        ensure_idle(aid)
        if kind==m.get('doc_type') and current.get('method')=='manual':return m
        previous=dict(current) if current else {'doc_type':m.get('doc_type'),'method':'legacy_registration','revision':0}
        entry={'doc_type':kind,'status':'confirmed','method':'manual','reason':'用户更正；后续新任务使用此类型，历史运行保持原类型',
               'evidence':'','page':None,'revision':version+1,'updated_at':now()}
        m.setdefault('classification_history',[previous]);m['classification_history'].append(entry)
        m.update(doc_type=kind,classification=entry);write(p,rows)
        return m
