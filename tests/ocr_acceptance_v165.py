"""Fresh, real ONNX CPU OCR; synthetic faults are separately labelled."""
import sys,time,uuid,statistics,copy,json,urllib.request
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,CONFIG,read,write,now
from pipeline.parser_regions import parse,close_engine,engine_for
from pipeline.ocr_process import OCRProcess,OCRFailure

def main():
    out={'version':'1.6.5','started_at':now(),'new_real_API_requests':0,'cold_rounds':[],'notice':'真实扫描页的工程稳定性检查；故障为注入测试，非独立业务准确率'}
    for i in range(3):
        namespace='v165-cold-'+str(i)+'-'+uuid.uuid4().hex
        d=parse('1225426711',True,progress=lambda s:print(s,flush=True),cache_namespace=namespace)
        assert not d['cache_hit'] and len(d['pages'])==3
        assert all(not r['cache_hit'] for p in d['pages'] for r in p['regions'])
        out['cold_rounds'].append({'round':i+1,'status':d['status'],'parser_key':d['parser_key'],'elapsed_seconds':d['elapsed_seconds'],'pages':[{'page':p['page'],'status':p['parse_status'],'timings':p['timings'],'regions':p['regions']} for p in d['pages']]})
        write(ROOT/'reports/ocr-acceptance-v165.json',out)
    cached=parse('1225426711',True,cache_namespace=namespace);assert cached['cache_hit'];out['cache_replay']={'cache_hit':True,'parser_key':cached['parser_key']}
    # Only first page fails. Actual OCR on subsequent pages continues, and
    # retry must not recognize successful pages again.
    namespace='v165-fault-'+uuid.uuid4().hex;real=engine_for(CONFIG['ocr']);calls=[]
    class FaultOnce:
        process=real.process
        def start(self,**kw):return real.start(**kw)
        def predict(self,image,timeout):
            calls.append(str(image))
            if len(calls)==1:raise OCRFailure('worker_crash','注入的首次工作进程退出','reports/injected-worker')
            return real.predict(image,timeout)
    with patch('pipeline.parser_regions.engine_for',return_value=FaultOnce()):failed=parse('1225426711',True,cache_namespace=namespace)
    assert failed['status']=='partial_failure' and failed['pages'][0]['parse_status']=='partial_failure'
    before=[read(ROOT/'cache/v133'/failed['parser_key']/f'p{p}-r1.json')['record'] for p in (2,3)]
    resumed=parse('1225426711',True,retry_pages=[1],cache_namespace=namespace)
    assert all(r['cache_hit'] for p in resumed['pages'][1:] for r in p['regions'])
    after=[read(ROOT/'cache/v133'/failed['parser_key']/f'p{p}-r1.json')['record'] for p in (2,3)]
    assert before==after
    out['failure_recovery']={'failed_status':failed['status'],'resumed_status':resumed['status'],'success_pages_unchanged':True,'successful_pages_cache_hit':True,'failure_image':failed['pages'][0]['regions'][0]['image'],'failure_reason':failed['pages'][0]['regions'][0]['error']}
    close_engine();worker=OCRProcess(copy.deepcopy(CONFIG['ocr']));image=ROOT/d['pages'][0]['regions'][0]['image']
    try:
        worker.start();worker.process.kill();worker.process.wait()
        try:worker._wait(worker.folder/'crash-test.json',.5,'forced crash');raise AssertionError('未检测工作进程退出')
        except OCRFailure as e:out['forced_crash']=e.code
        worker.start()
        try:worker._wait(worker.folder/'timeout-test.json',.05,'forced timeout');raise AssertionError('未检测超时')
        except OCRFailure as e:out['forced_timeout']=e.code
        tick=time.monotonic();r=worker.predict(image,180);out['worker_recovered']={'lines':len(r['lines']),'elapsed_seconds':time.monotonic()-tick}
        assert out['forced_crash']=='worker_crash' and out['forced_timeout']=='timeout' and r['lines']
    finally:worker.close()
    times=[p['timings']['processing_seconds'] for r in out['cold_rounds'] for p in r['pages']]
    out['median_page_seconds']=statistics.median(times);out['maximum_page_seconds']=max(times)
    out['performance_passed']=out['median_page_seconds']<=60 and out['maximum_page_seconds']<=180
    out['stability_passed']=all(r['status']=='parsed' for r in out['cold_rounds']) and resumed['status']=='parsed'
    out['finished_at']=now();write(ROOT/'reports/ocr-acceptance-v165.json',out);print(json.dumps({k:out[k] for k in ('stability_passed','performance_passed','median_page_seconds','maximum_page_seconds')},ensure_ascii=False))

if __name__=='__main__':
    with patch('httpx.Client.send',side_effect=AssertionError('本轮禁止真实模型HTTP')):
        try:main()
        finally:close_engine()
