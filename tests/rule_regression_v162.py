"""31 training documents: native/OCR rules only; no answer import and no API."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from pipeline.common import ROOT,read,write,now
from pipeline.release_runner import run
from pipeline.parser import close_engine
from pipeline.release_guard import eligible
from pipeline.quality_metrics import summary,export_xlsx

def main():
 rows=[];corpus=read(ROOT/'config/retrieval-corpus.json')['documents']
 with patch('pipeline.model_pool_v1425.CapabilityRouter.call',side_effect=AssertionError('本轮禁止真实API')):
  for n,m in enumerate(corpus,1):
   aid=m['announcement_id'];eligible(aid,True)
   print(f"{n}/31 {aid} {m['doc_type']}",flush=True)
   r=run(aid,'ocr_rules',progress=lambda s:print('  '+s,flush=True));assert r['new_api_calls']==0
   rows.append(r);write(ROOT/'reports/rule31-regression-v162.json',{'version':'1.6.2','time':now(),'runs':rows,'new_real_API_requests':0,'business_quality':'开发工程检查；非独立准确率'})
   print(json.dumps(r,ensure_ascii=False),flush=True)
 close_engine();s=summary();write(ROOT/'reports/quality-summary-v162.json',s)
 (ROOT/'reports/质量记录_v1.6.2.xlsx').write_bytes(export_xlsx(s))
 print(json.dumps({k:s[k] for k in ('processing','structure','evidence')},ensure_ascii=False),flush=True)
if __name__=='__main__':main()

