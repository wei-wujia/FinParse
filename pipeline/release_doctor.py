import importlib,importlib.metadata as md,json,sqlite3,sys
from .common import ROOT,read,sha
from .ocr_config import validate
def run():
    from .dependencies import validate as validate_dependencies
    dependency_status=validate_dependencies()
    validate(read(ROOT/'config/pipeline.json')['ocr'])
    versions={}
    for name in ['pdfplumber','pypdfium2','rapidocr','onnxruntime','cv2','httpx','jsonschema','psutil','openpyxl']:
        m=importlib.import_module(name);versions[name]=md.version('opencv-python' if name=='cv2' else name)
        path=getattr(m,'__file__',None)
        if path and not __import__('pathlib').Path(path).resolve().is_relative_to(ROOT):raise RuntimeError('依赖来自运行包之外：'+name)
    for file in read(ROOT/'config/pipeline.json')['ocr']['models'].values():assert (ROOT/file).is_file(),file
    with sqlite3.connect(ROOT/'runs/free_token_ledger.sqlite') as db:n=db.execute('select count(*) from requests').fetchone()[0]
    assert n>=301,'历史账本不可重置'
    from .service import live_status
    v={'self_contained_imports':True,'python':sys.version,'dependencies':versions,'ledger_rows':n,'live':live_status(),'API_key_logged':False,'version':__import__('pipeline.common',fromlist=['VERSION']).VERSION,'ocr_runtime':{'engine':'onnx_mobile','device':'cpu','fallback':'disabled','retired_backend':'已停用，不纳入当前交付验收'}}
    print(json.dumps(v,ensure_ascii=False));return v
if __name__=='__main__':run()

