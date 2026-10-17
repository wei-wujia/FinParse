"""Manual acceptance entry: standard OCR on raster copies of allowed train pages."""
from pathlib import Path
import tempfile,time
import pypdfium2 as pdfium
from pipeline.common import ROOT,write
from pipeline.catalog import catalog
from pipeline.document_classifier import classify_pdf,native_title
from pipeline.parser_regions import close_engine


def main():
    rows=[]
    with tempfile.TemporaryDirectory(prefix='upload-ocr-',dir=ROOT/'cache') as folder:
        for kind,aid in [('pledge','1225278254'),('bid','1225394397'),('equity','1225570875')]:
            meta=next(x for x in catalog() if x['doc_type']==kind and x['effective_split']=='train' and x['announcement_id']==aid)
            native=(ROOT/'data/pdfs'/meta['filename']).read_bytes();first=native_title(native)
            with pdfium.PdfDocument(native) as source:
                page=source[0];width,height=page.get_size();pil=page.render(scale=2).to_pil();page.close()
                target=pdfium.PdfDocument.new();outpage=target.new_page(width,height)
                bitmap=pdfium.PdfBitmap.from_pil(pil);obj=pdfium.PdfImage.new(target);obj.set_bitmap(bitmap)
                obj.set_matrix(pdfium.PdfMatrix(width,0,0,height,0,0));outpage.insert_obj(obj);outpage.gen_content()
                path=Path(folder)/(kind+'.pdf');target.save(path);outpage.close();target.close();bitmap.close();pil.close()
            data=path.read_bytes();assert native_title(data)['status']=='needs_review'
            tick=time.monotonic();result=classify_pdf(data);seconds=round(time.monotonic()-tick,2)
            print(kind,seconds,result,flush=True)
            rows.append({'announcement_id':aid,'kind':kind,'native':first,'scan':result,'seconds':seconds,
                         'passed':result.get('doc_type')==kind and result.get('method')=='local_title_ocr'})
    close_engine()
    report={'passed':all(x['passed'] for x in rows),'cases':rows,'new_API_calls':0,
            'scope':'three permitted training first-page raster copies; OCR routing check, not independent extraction accuracy'}
    write(ROOT/'reports/upload-real-title-ocr.json',report)
    if not report['passed']:raise AssertionError('Title OCR classification')


if __name__=='__main__':main()
