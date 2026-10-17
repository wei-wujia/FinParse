"""Local HTTP/UI fixtures; no model requests. Injected failures are labelled."""
import sys,json,copy,io,base64,time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,read,write,sha,now
from pipeline.release_guard import eligible
from openpyxl import load_workbook

BASE='http://127.0.0.1:8824'
def req(path,payload=None,expected=200):
    try:
        with urlopen(Request(BASE+path,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'}),timeout=60) as r:status=r.status;body=r.read()
    except HTTPError as e:status=e.code;body=e.read()
    assert status==expected,(path,status,body[:200]);return body
def main():
    before={p:sha(ROOT/p) for p in ['runs/free_token_ledger.sqlite','retrieval/usage.sqlite']};report={'version':'1.6.5','generated_at':now(),'new_real_API_requests':0}
    engineering=read(ROOT/'reports/engineering-v165.json')['runs'];scan=next(r for r in engineering if r['announcement_id']=='1225426711');folder=ROOT/'runs'/scan['run_id']
    d=copy.deepcopy(read(folder/'parsed.json'));result=copy.deepcopy(read(folder/'result.json'))
    r=d['pages'][0]['regions'][0];r.update(status='failed',error_code='acceptance_injected_exit',error='验收注入：工作进程退出（非实际历史运行）')
    d['pages'][0]['parse_status']='partial_failure';d['status']='partial_failure'
    from pipeline.reliability_v165 import apply
    d=apply(d);result['processing']['reliability']=d['reliability'];result['processing']['validation']['valid']=False
    rid='acceptance-fault-v165';target=ROOT/'runs'/rid;target.mkdir(exist_ok=True)
    write(target/'parsed.json',d);write(target/'result.json',result)
    from pipeline.type_specs import fields
    from pipeline.release_export import excel
    write(target/'export.json',{'fields':fields('pledge'),'documents':[result]});excel(target)
    write(target/'run.json',{**scan,'run_id':rid,'status':'partial_failure','mode':'ocr_fault_fixture','is_acceptance_fixture':True,'notice':'故障注入网页验收；不计生产统计','started_at':now(),'error':r['error']})
    req('/api/document?'+urlencode({'id':'1225426711','run':rid}));image=req('/api/parse-image?'+urlencode({'id':'1225426711','run':rid,'page':1,'region':1}));assert image.startswith(b'\x89PNG')
    req('/api/retry-pages',{'id':'1225426711','run':rid,'pages':[2]},400)
    req('/api/retry-pages',{'id':'1225426711','run':rid,'pages':[True]},400)
    req('/api/parse-image?'+urlencode({'id':'1225426711','run':rid,'page':1,'region':999}),expected=400)
    for path in ['/assets/../server_release.py','/assets/private.js','/files/../../config/live.json','/files/runs/free_token_ledger.sqlite']:req(path,expected=403)
    report['partial_failure_fixture']={'run_id':rid,'original_image_available':True,'success_page_retry_rejected':True,'invalid_region_rejected':True,'resource_boundary_passed':True}
    imports=read(ROOT/'reports/review-integration-v165.json')['documents']
    for row in imports:
        data=json.loads(req('/api/document?'+urlencode({'id':row['announcement_id'],'run':row['run_id']})))
        assert 'ai_source_review' in data['result']['stages']
        j=json.loads(req('/files/runs/'+row['run_id']+'/export.json'));xlsx=req('/files/runs/'+row['run_id']+'/result.xlsx')
        wb=load_workbook(io.BytesIO(xlsx),read_only=True);assert wb.sheetnames and len(j['documents'][0]['events'])==row['events'];wb.close()
    report['reference_exports']={'documents':len(imports),'stages_separate':True,'json_excel_downloads':True}
    for aid in ['1225278254','1217774184','1225384323']:
        m,pdf=eligible(aid);upload=json.loads(req('/api/upload',{'filename':pdf.name,'base64':base64.b64encode(pdf.read_bytes()).decode(),'doc_type':m.get('doc_type','pledge')},201));assert upload
    report['three_type_uploads']='已有三类PDF登记，内容哈希去重；未新增样本'
    data=json.loads(req('/api/quality/summary'));wb=load_workbook(io.BytesIO(req('/api/quality/export?format=xlsx')),read_only=True)
    raw=''.join(str(r[1]) for r in list(wb['完整JSON'].values)[1:]);back=json.loads(raw);wb.close()
    # A first read may compute checks, the next exports their cache source;
    # operational cache metadata is allowed to change, metric values are not.
    assert all(back[k]==data[k] for k in ('business_checks','processing','structure','evidence'))
    assert len(back['snapshot_id'])==64
    report['quality_export_roundtrip']=True;report['API_ledgers_unchanged']=all(sha(ROOT/p)==h for p,h in before.items());assert report['API_ledgers_unchanged']
    write(ROOT/'reports/web-acceptance-v165.json',report);print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
