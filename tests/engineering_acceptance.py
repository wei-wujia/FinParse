"""Real CPU worker failures, warm runs, source cache and three-type roundtrip."""
import copy,json,statistics,time,urllib.request
from pipeline.common import ROOT,read,write,CONFIG
from pipeline.ocr_process import OCRProcess,OCRFailure
from pipeline.release_runner import run
from pipeline.release_export import roundtrip

def main():
    rows=read(ROOT/'reports/pledge10-regression.json');scan=next(r for r in rows if r['announcement_id']=='1225426711')
    doc=read(ROOT/'runs'/scan['run_id']/'parsed.json');image=ROOT/doc['pages'][0]['regions'][0]['image']
    worker=OCRProcess(copy.deepcopy(CONFIG['ocr']));start=time.monotonic();ready=worker.start();load=time.monotonic()-start
    cold=[]
    for _ in range(3):
        tick=time.monotonic();v=worker.predict(image,180);cold.append({'seconds':time.monotonic()-tick,'lines':len(v['lines']),'engine':v['engine']})
    worker.process.kill();worker.process.wait()
    try:worker._wait(worker.folder/'missing-acceptance.json',.5,'forced crash');raise AssertionError('未检测工作进程退出')
    except OCRFailure as ex:crash=ex.code
    worker.start()
    try:worker._wait(worker.folder/'missing-timeout.json',.05,'forced timeout');raise AssertionError('未检测超时')
    except OCRFailure as ex:timeout=ex.code
    recovered=worker.predict(image,180);worker.close()
    status=json.loads(urllib.request.urlopen('http://127.0.0.1:8818/api/status').read());assert status['version']=='1.6.2'
    reread=run('1225426711','ocr_rules');assert reread['cache_hit'];assert reread['new_api_calls']==0
    all_exports=[roundtrip(ROOT/'runs'/r['run_id']) for r in rows]
    extra=[]
    for aid in ['1225394397','1225570875']:
        r=run(aid,'ocr_rules');assert r['status']=='completed';extra.append(r)
    result={'true_scan_pages':len(doc['pages']),'scan_initial_pipeline_seconds':scan['elapsed_seconds'],'worker_initialization_seconds':load,'warm_true_OCR_three_runs':cold,'warm_median_seconds':statistics.median(r['seconds'] for r in cold),'warm_max_seconds':max(r['seconds'] for r in cold),'worker_crash':crash,'worker_timeout':timeout,'recovered_lines':len(recovered['lines']),'web_still_available':True,'parse_cache_replay':reread,'pledge10_export_roundtrip':all_exports,'bid_equity_rule_runs':extra,'independent_accuracy':False}
    assert crash=='worker_crash' and timeout=='timeout' and recovered['lines'];assert result['warm_max_seconds']<=180
    write(ROOT/'reports/engineering-acceptance.json',result);print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()
