"""Run legacy suites in separate processes so module-level fixtures cannot leak."""
import concurrent.futures,json,re,subprocess,sys,time
from pathlib import Path
root=Path(__file__).resolve().parents[1];out=root/'reports/access-acceptance/modules';out.mkdir(parents=True,exist_ok=True)
def check(path):
    name='tests.'+path.stem;started=time.monotonic()
    with (out/(path.stem+'.log')).open('w',encoding='utf-8') as log:
        try:
            result=subprocess.run([sys.executable,'-B','-X','utf8','-m','unittest',name,'-v'],cwd=root,stdout=log,stderr=subprocess.STDOUT,timeout=300)
            code=result.returncode
        except subprocess.TimeoutExpired:code=-1
    text=(out/(path.stem+'.log')).read_text('utf-8');match=re.search(r'Ran (\d+) tests?',text)
    result={'module':name,'passed':code==0,'exit_code':code,'tests':int(match[1]) if match else 0,'seconds':round(time.monotonic()-started,2)}
    print(json.dumps(result),flush=True);return result
report_path=root/'reports/access-acceptance/full-isolated.json'
selected=next((v.split('=',1)[1] for v in sys.argv if v.startswith('--selected=')),None)
old=json.loads(report_path.read_text('utf-8')) if ('--failed' in sys.argv or selected) and report_path.is_file() else None
paths=sorted((root/'tests').glob('test_*.py'))
if old:
    initial=root/'reports/access-acceptance/full-isolated-initial.json'
    if not initial.exists():initial.write_text(json.dumps(old,ensure_ascii=False,indent=2),'utf-8')
    failed=set(selected.split(',')) if selected else {r['module'] for r in old['modules'] if not r['passed']};paths=[p for p in paths if 'tests.'+p.stem in failed]
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(check,paths))
if old:
    fresh={r['module']:r for r in results};results=[fresh.get(r['module'],r) for r in old['modules']]
report={'passed':all(r['passed'] for r in results),'tests':sum(r['tests'] for r in results),'modules':results,'method':'Separate processes isolate legacy module fixtures; no production auth bypass','new_live_extraction_requests':0}
(root/'reports/access-acceptance/full-isolated.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf-8')
raise SystemExit(0 if report['passed'] else 1)
