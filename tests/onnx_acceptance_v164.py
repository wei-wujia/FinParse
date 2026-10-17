"""Fresh real local OCR, fault recovery, three-type exports; no model HTTP."""
import copy
import json
import statistics
import sys
import time
import urllib.request
from urllib.parse import urlencode
import uuid
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,CONFIG,read,write,now,sha
from pipeline.parser import parse,close_engine
from pipeline.ocr_process import OCRProcess,OCRFailure
from pipeline.release_runner import run
from pipeline.release_export import roundtrip

def finish_web_checks(out):
    runs=out['three_type_runs']
    base='http://127.0.0.1:8822'
    status=json.load(urllib.request.urlopen(base+'/api/status'))
    assert status['version']=='1.6.4' and status['ocr']['fallback']=='disabled'
    quality=json.load(urllib.request.urlopen(base+'/api/quality/summary'))
    issue=next(x for x in quality['issues']['items'] if x['id']=='paddle')
    assert issue['status']=='已停用，不纳入当前交付验收'
    for r in (runs[0],runs[-2],runs[-1]):
        query=urlencode({'id':r['announcement_id'],'run':r['run_id'],'page':1})
        assert urllib.request.urlopen(base+'/api/page?'+query).read().startswith(b'\x89PNG')
        assert urllib.request.urlopen(base+'/files/runs/'+r['run_id']+'/result.xlsx').read().startswith(b'PK')
    out['web_and_three_type_source_exports']=True
    out['performance_passed']=out['warm_median_seconds']<=60 and out['warm_max_seconds']<=180
    assert out['performance_passed']
    out['completed_at']=now();out['passed']=True
    write(ROOT/'reports/onnx-only-acceptance-v164.json',out)
    print(json.dumps({'passed':True,'fresh_scan_pages':3,'regression_documents':len(runs),
                      'warm_median_seconds':out['warm_median_seconds'],'new_real_API_requests':0},ensure_ascii=False))

def main():
    if '--resume-web-checks' in sys.argv:
        out=read(ROOT/'reports/onnx-only-acceptance-v164.json')
        assert out['fresh_scan']['status']=='parsed' and not out['fresh_scan']['old_cache_used']
        assert len(out['three_type_runs'])==12
        for r in out['three_type_runs']:assert r['status']=='completed' and roundtrip(ROOT/'runs'/r['run_id'])['exact_roundtrip']
        out['web_check_resume']='测试请求将运行ID正确URL编码；已成功的OCR和导出不重跑'
        return finish_web_checks(out)
    out={'version':'1.6.4','started_at':now(),'new_real_API_requests':0,
         'scope':'Windows CPU工程检查，不是独立抽取准确率'}
    write(ROOT/'reports/onnx-only-acceptance-v164.json',out)
    # A unique namespace prevents reuse of all historical parse/region caches.
    namespace='v164-cold-'+uuid.uuid4().hex
    doc=parse('1225426711',True,progress=lambda s:print(s,flush=True),cache_namespace=namespace)
    assert doc['status']=='parsed' and not doc['cache_hit'] and len(doc['pages'])==3
    records=[r for p in doc['pages'] for r in p['regions']]
    assert records and all(r['engine']=='onnx_mobile' and r['status']=='recognized' and not r['cache_hit'] for r in records)
    out['fresh_scan']={'announcement_id':'1225426711','source_sha256':doc['source_sha256'],
        'parser_key':doc['parser_key'],'pages':len(doc['pages']),'status':doc['status'],
        'old_cache_used':False,'elapsed_seconds':doc['elapsed_seconds'],
        'page_timings':[{'page':p['page'],'timings':p['timings'],'regions':p['regions']} for p in doc['pages']]}
    write(ROOT/'reports/onnx-only-acceptance-v164.json',out)
    cached=parse('1225426711',True,cache_namespace=namespace)
    assert cached['cache_hit']
    out['new_cache_replay']={'hit':True,'parser_key':cached['parser_key']}
    image=ROOT/records[0]['image'];close_engine()
    worker=OCRProcess(copy.deepcopy(CONFIG['ocr']))
    try:
        tick=time.monotonic();ready=worker.start();out['worker_initialization_seconds']=time.monotonic()-tick
        warm=[]
        for i in range(3):
            tick=time.monotonic();result=worker.predict(image,180)
            assert result['lines'] and result['engine']=='onnx_mobile'
            warm.append({'round':i+1,'elapsed_seconds':time.monotonic()-tick,'lines':len(result['lines']),
                         'timings':result['timings'],'engine':result['engine']})
        out['warm_real_OCR']=warm
        out['warm_median_seconds']=statistics.median(r['elapsed_seconds'] for r in warm)
        out['warm_max_seconds']=max(r['elapsed_seconds'] for r in warm)
        worker.process.kill();worker.process.wait()
        try:worker._wait(worker.folder/'forced-missing.json',.5,'forced crash');raise AssertionError('missing crash detection')
        except OCRFailure as e:out['forced_crash']=e.code
        worker.start()
        try:worker._wait(worker.folder/'forced-timeout.json',.05,'forced timeout');raise AssertionError('missing timeout detection')
        except OCRFailure as e:out['forced_timeout']=e.code
        result=worker.predict(image,180);out['recovered_lines']=len(result['lines'])
        assert out['forced_crash']=='worker_crash' and out['forced_timeout']=='timeout' and result['lines']
    finally:worker.close()
    write(ROOT/'reports/onnx-only-acceptance-v164.json',out)

    # Failure must remain visible; no fallback can turn a lost table into success.
    class IncompleteWorker:
        process=object()
        def start(self,**kwargs):return {'load_seconds':0}
        def predict(self,image,timeout):
            return {'status':'recognized','raw_path':'reports/fixture-no-model.json','lines':[{'line_index':0,'text':'股东名称100','confidence':1,'bbox':[1,1,100,20]}],
                    'tables':[],'table_suspected':True,'learned_tables':False,'image_size':[100,100],
                    'timings':{},'worker_session':'simulated-missing-table','engine':'onnx_mobile','versions':{}}
    with patch('pipeline.parser_regions.engine_for',return_value=IncompleteWorker()):
        failed=parse('1225426711',True,cache_namespace='v164-failure-'+uuid.uuid4().hex)
    assert failed['status']=='partial_failure' and all(p['parse_status']=='partial_failure' for p in failed['pages'])
    out['table_failure_is_partial_failure']=True
    out['failed_parse_does_not_replace_success_cache']=parse('1225426711',True,cache_namespace=namespace)['cache_hit']

    runs=[]
    ids=read(ROOT/'config/工程样本10份.json')+['1217774184','1225573371']
    for aid in ids:
        print('三类流程回归：'+aid,flush=True)
        info=run(aid,'ocr_rules',progress=lambda s:print(s,flush=True));runs.append(info)
        assert info['status']=='completed',info
        assert info['new_api_calls']==0 and roundtrip(ROOT/'runs'/info['run_id'])['exact_roundtrip']
        out['three_type_runs']=runs;write(ROOT/'reports/onnx-only-acceptance-v164.json',out)
    assert set(r['doc_type'] for r in runs)=={'pledge','bid','equity'}
    out['new_cache_run_replay']=run('1225426711','ocr_rules')
    assert out['new_cache_run_replay']['cache_hit']
    write(ROOT/'reports/onnx-only-acceptance-v164.json',out)
    # Validate read-only UI and source/export endpoints; do not submit LLM jobs.
    finish_web_checks(out)
    close_engine()

if __name__=='__main__':
    # The only subprocess is local OCR. This parent process cannot send model HTTP.
    with patch('httpx.Client.send',side_effect=AssertionError('本轮禁止真实模型HTTP')):
        try:main()
        finally:close_engine()
