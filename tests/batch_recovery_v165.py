"""Three-type real local batch, followed by a labelled interrupted-job fixture."""
import sys,json,time
from pathlib import Path
from urllib.request import Request,urlopen
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,read,write,sha,now
from pipeline import jobs
from pipeline.release_export import roundtrip
BASE='http://127.0.0.1:8824'
def call(path,payload=None):
    with urlopen(Request(BASE+path,data=json.dumps(payload).encode() if payload else None,headers={'Content-Type':'application/json'}),timeout=60) as r:return json.loads(r.read())
def wait(jid):
    deadline=time.monotonic()+60
    while time.monotonic()<deadline:
        j=read(jobs.job_path(jid))
        if j['status']!='running':return j
        time.sleep(.2)
    raise TimeoutError('本地批次未结束')
def main():
    before={p:sha(ROOT/p) for p in ('runs/free_token_ledger.sqlite','retrieval/usage.sqlite')};ids=['1225278254','1217774184','1225384323']
    j=call('/api/jobs',{'ids':ids,'mode':'ocr_rules'});j=wait(j['job_id']);assert j['status']=='completed' and len(j['items'])==3
    report={'version':'1.6.5','time':now(),'three_type_batch':j,'roundtrip':roundtrip(jobs.job_path(j['job_id']).parent),'new_real_API_requests':0}
    # Persisted state mimics a service interruption after the first real item.
    fixture=jobs.create(ids,'ocr_rules');fixture['items'][0]=j['items'][0].copy();fixture['items'][1]['status']='running';fixture.update(status='running',is_acceptance_fixture=True,message='验收注入：完成首项后中断；不是生产故障')
    write(jobs.job_path(fixture['job_id']),fixture);jobs.recover();interrupted=read(jobs.job_path(fixture['job_id']));assert interrupted['status']=='interrupted'
    original=fixture['items'][0]['run_id'];call('/api/resume',{'job_id':fixture['job_id']});resumed=wait(fixture['job_id'])
    assert resumed['status']=='completed' and resumed['items'][0]['run_id']==original
    assert all(i['new_api_calls']==0 for i in resumed['items'])
    report['interrupted_fixture_resume']={'job':resumed,'completed_item_run_unchanged':True,'roundtrip':roundtrip(jobs.job_path(resumed['job_id']).parent)}
    report['API_ledgers_unchanged']=all(sha(ROOT/p)==h for p,h in before.items());assert report['API_ledgers_unchanged']
    write(ROOT/'reports/batch-recovery-v165.json',report);print('三类真实本地批处理、注入中断恢复及导出回读通过')
if __name__=='__main__':main()
