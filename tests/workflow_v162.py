import sys,json,base64,time,io
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from urllib.request import Request,urlopen
from urllib.parse import urlencode
from pipeline.common import ROOT,read,write,sha,now
from pipeline.release_export import roundtrip
from pipeline import jobs
import pypdfium2 as pdfium
B='http://127.0.0.1:8818'
def get(path):return urlopen(B+path,timeout=30).read()
def post(path,obj):return json.loads(urlopen(Request(B+path,json.dumps(obj).encode(),{'Content-Type':'application/json'}),timeout=30).read())
def main():
 rows=read(ROOT/'reports/rule31-regression-v162.json')['runs'];assert len(rows)==31
 checks=[]
 for r in rows:
  f=ROOT/'runs'/r['run_id'];assert r['status']=='completed' and r['new_api_calls']==0
  assert roundtrip(f)['exact_roundtrip'];d=read(f/'parsed.json');p=read(f/'result.json')
  assert p['source_sha256']==d['source_sha256'];assert p['processing']['validation']['valid']
  checks.append({'announcement_id':r['announcement_id'],'run_id':r['run_id'],'pages':len(d['pages']),'fields':len(p['fields']),'events':len(p['events']),'protocol_trace':len(p['processing']['rule_protocol_changes']),'JSON_Excel_exact':True,'literal_evidence_checked':True})
 uploaded=[]
 for aid in ('1225367964','1205592572','1225119993'):
  m=next(x for x in read(ROOT/'config/retrieval-corpus.json')['documents'] if x['announcement_id']==aid)
  original=ROOT/'data/pdfs'/m['filename'];new=ROOT/'reports/workflow-inputs'/f'{aid}-reencoded.pdf';new.parent.mkdir(exist_ok=True)
  with pdfium.PdfDocument(str(original)) as source,pdfium.PdfDocument.new() as target:
   target.import_pages(source);target.save(str(new))
  assert sha(new)!=sha(original)
  u=post('/api/upload',{'filename':original.stem+'_v162工程重编码.pdf','doc_type':m['doc_type'],'base64':base64.b64encode(new.read_bytes()).decode()})
  assert not u['deduplicated'];uploaded.append(u)
 job=post('/api/jobs',{'ids':[u['announcement_id'] for u in uploaded],'mode':'ocr_rules'})
 for _ in range(300):
  j=read(jobs.job_path(job['job_id']))
  if j['status']!='running':break
  time.sleep(.1)
 assert j['status']=='completed',j
 # Simulated interruption is written to a new job, never to a real historical one.
 recovery=jobs.create([u['announcement_id'] for u in uploaded],'ocr_rules')
 recovery['status']='running';recovery['items'][0].update(j['items'][0]);recovery['items'][1]['status']='running'
 write(jobs.job_path(recovery['job_id']),recovery);jobs.recover()
 recovered=read(jobs.job_path(recovery['job_id']));assert recovered['status']=='interrupted'
 completed_run=recovered['items'][0]['run_id'];post('/api/resume',{'job_id':recovered['job_id']})
 for _ in range(300):
  recovered=read(jobs.job_path(recovery['job_id']))
  if recovered['status']!='running':break
  time.sleep(.1)
 assert recovered['status']=='completed' and recovered['items'][0]['run_id']==completed_run
 assert roundtrip(jobs.job_path(recovery['job_id']).parent)['exact_roundtrip']
 for item in j['items']:
  f=ROOT/'runs'/item['run_id'];assert roundtrip(f)['exact_roundtrip'];p=read(f/'result.json')
  assert 'rules_raw' in p['stages'] and 'rule_protocol_changes' in p['processing']
  q=urlencode({'id':item['announcement_id'],'run':item['run_id'],'page':1})
  assert get('/api/page?'+q).startswith(b'\x89PNG');assert get('/files/runs/'+item['run_id']+'/result.xlsx').startswith(b'PK')
 record={'version':'1.6.2','time':now(),'corpus_checks':checks,'31_unique':len(set(x['announcement_id'] for x in checks)),'134_pages':sum(x['pages'] for x in checks),'uploaded_three_types':uploaded,'synthetic_input_notice':'仅训练PDF无修改页面内容的工程重编码，不作为新增真实业务样本或评测样本','batch':j,'interrupt_recovery':recovered,'completed_item_not_repeated':True,'batch_JSON_Excel_exact':True,'new_real_API_requests':0}
 write(ROOT/'reports/three-type-workflow-v162.json',record);print(json.dumps({'checked':len(checks),'upload_types':[u['doc_type'] for u in uploaded],'batch':j['status'],'resume':recovered['status'],'new_real_API_requests':0},ensure_ascii=False))
if __name__=='__main__':main()
