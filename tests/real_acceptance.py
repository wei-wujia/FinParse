"""Explicit opt-in training-only HTTP acceptance. Importing never sends requests."""
import argparse,json,time,urllib.request
from pipeline.common import ROOT,read,write
BASE='http://127.0.0.1:8818'
def request(path,data=None):
    req=urllib.request.Request(BASE+path,data=json.dumps(data).encode() if data else None,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=20) as r:return json.loads(r.read())
def main():
    p=argparse.ArgumentParser();p.add_argument('--live',action='store_true');args=p.parse_args()
    if not args.live:
        print('No requests sent. To explicitly run/resume the three-document live acceptance, use --live.')
        return 0
    target=ROOT/'reports/real-acceptance-job.json'
    if target.exists():j=read(target)
    else:
        j=request('/api/jobs',{'ids':['1225278254','1225394397','1225570875'],'mode':'ocr_llm_live'});write(target,j)
    while True:
        current=next(x for x in request('/api/status')['jobs'] if x['job_id']==j['job_id']);write(ROOT/'reports/real-acceptance-progress.json',current)
        print(json.dumps({'status':current['status'],'message':current['message'],'items':current['items']},ensure_ascii=False),flush=True)
        if current['status']!='running':return 0 if current['status']=='completed' else 1
        time.sleep(15)
if __name__=='__main__':raise SystemExit(main())
