"""Local derived status; source rules, model stages and historical decisions stay separate."""
import copy,sqlite3
from collections import Counter
from pathlib import Path
from datetime import datetime
from .common import ROOT,read,sha,fingerprint,now,write
from .verified_files import read

VERSION='1.6.11'
MODES=('rules','ocr_rules','ocr_llm_live')

def latest(rows, mode=None):
    out={}
    for r in rows:
        if r.get('is_mock') or r.get('acceptance_fixture') or r.get('mode') not in MODES:continue
        if mode and r['mode']!=mode:continue
        aid=r.get('announcement_id')
        try:key=(datetime.fromisoformat(r['started_at'].replace('Z','+00:00')).timestamp(),r.get('run_id',''))
        except (KeyError,ValueError,TypeError):continue
        previous=out.get(aid)
        if aid and (not previous or key>(datetime.fromisoformat(previous['started_at'].replace('Z','+00:00')).timestamp(),previous.get('run_id',''))):out[aid]=r
    return out

def report_group(root,path):
    p=root/path
    if not p.exists():return {'available':False,'source':path,'documents':0,'events':None,'status_counts':{}}
    d=read(p);rows=d.get('runs',d.get('documents',[]))
    return {'available':True,'source':path,'sha256':sha(p),'documents':len(rows),
            'events':sum(r.get('event_count',0) for r in rows),'status_counts':dict(Counter(r['status'] for r in rows)),
            'source_scope':d.get('notice',d.get('scope','历史检查范围')),'status_counts_basis':'原运行登记状态；当前门禁与AI参考候选另列'}

def summary(root=None,run_rows=None):
    root=Path(root or ROOT)
    rows=run_rows if run_rows is not None else [read(p) for p in (root/'runs').glob('*/run.json')]
    ids={m['announcement_id'] for m in read(root/'config/retrieval-corpus.json')['documents']}
    selected={k:v for k,v in latest(rows).items() if k in ids}
    groups={'core_source_rules':report_group(root,'reports/engineering-v1611.json' if (root/'reports/engineering-v1611.json').exists() else 'reports/engineering-v1610.json'),
            'OCR_source_rules':report_group(root,'reports/ocr-business-v1610.json')}
    for label,path in [('historical_two','reports/live-history-two-replay-v1611.json'),('complex_six_original','reports/complex-training-live-v1611.json'),('complex_six_AI','reports/complex-training-AI-review-v1611.json')]:
        if (root/path).is_file():groups[label]=report_group(root,path)
    models=latest(rows,'ocr_llm_live');rules=latest([r for r in rows if r.get('mode') in ('rules','ocr_rules')])
    per=[]
    for aid in sorted(ids):
        stages={}
        for label,r in [('source_rules',rules.get(aid)),('real_model_pipeline',models.get(aid))]:
            if not r:continue
            stages[label]={k:r.get(k) for k in ('run_id','version','mode','status','started_at','event_count','new_api_calls','model_response_source')}
            stages[label]['result_path']='runs/'+r['run_id']+'/result.json'
        per.append({'announcement_id':aid,'latest_run_id':selected.get(aid,{}).get('run_id'),'stages':stages})
    ledger=root/'runs/free_token_ledger.sqlite'
    usage={'available':False}
    if ledger.exists():
        with sqlite3.connect(ledger.resolve().as_uri()+'?mode=ro',uri=True) as c:
            requests=list(c.execute('SELECT model,actual_tokens,state FROM requests'))
        usage={'available':True,'requests':len(requests),'known_actual_tokens':sum(x[1] for x in requests if isinstance(x[1],int)),
               'unknown_usage_requests':sum(x[1] is None for x in requests),'state_counts':dict(Counter(x[2] for x in requests)),
               'scope':'全部历史生成式账本；不是本版新增，也不是实时余额'}
    out={'version':VERSION,'generated_at':now(),'scope_documents':len(ids),'latest_status_counts':dict(Counter(r['status'] for r in selected.values())),
         'groups':groups,'documents':per,'usage':usage,'new_API_calls':0,'independent_accuracy':None,
         'notice':'当前运行、源规则、真实模型各阶段及历史核验分别展示；通过门禁不代表独立准确率。'}
    out['snapshot_id']=fingerprint({k:v for k,v in out.items() if k!='generated_at'})
    return out

def issues(root=None):
    root=Path(root or ROOT);out=copy.deepcopy(read(root/'history/remaining-issues.json'));state=summary(root)
    by={r['announcement_id']:r for r in state['documents']};core=state['groups']['core_source_rules'];ocr=state['groups']['OCR_source_rules']
    for item in out['items']:
        item.setdefault('historical_description_v1610',{k:item.get(k) for k in ('status','reason','evidence','updated_at')})
        key=item['id']
        if key=='ocr-integration166':
            item.update(status=f"{ocr['documents']}份OCR后源规则业务检查：{ocr['status_counts']}",
                        reason=f"按报告逐运行相加共{ocr['events']}条事件；复用已有解析，不是新增OCR或真实模型成绩。旧11条为汇总错误，保留历史记录。",evidence=ocr['source'],record_scope='当前源规则检查')
        elif key in ('release-engineering','rule-coverage-new-upload','source-coverage-v165'):
            item.update(status=f"当前基线：{core['documents']}份源规则{core['status_counts']}",reason=f"共{core['events']}事件；主体冲突和比例分母不足保留。各类模型运行另列。",evidence=core['source'],record_scope='当前源规则基线')
        elif key.startswith('batch-') and key[6:] in by:
            stages=by[key[6:]]['stages'];item['current_runs']=stages
            model=stages.get('real_model_pipeline');rule=stages.get('source_rules')
            item.update(status=('当前模型流程：'+model['status'] if model else '尚无正式真实模型运行')+('；源规则：'+rule['status'] if rule else ''),
                        reason='当前运行在current_runs中分别列出；历史核验失败仍保留在historical_description_v1610，不能视作本次原始模型成绩。',record_scope='按模式分别选最新运行')
        elif key in ('historic-usage','live-v169','alias-stability','business-v1610','live-v1610','batch166'):
            item['record_scope']='历史记录，非当前状态'
            item['status']='历史归档：'+item['historical_description_v1610']['status']
    out['items']=[i for i in out['items'] if i['id'] not in ('batch-recovery-v1611','complex-training-v1611')]
    batch=root/'reports/batch-recovery-v1611.json'
    if batch.exists():
        b=read(batch);out['items'].append({'id':'batch-recovery-v1611','title':'本版100份批处理与提交间隙恢复','status':'工程恢复检查通过',
          'reason':'第25份收件与导出完成后强制退出；25个运行ID保留，只续跑剩余75份。结束分布：'+str(b['counts'])+'。不计作100份业务通过。','evidence':'reports/batch-recovery-v1611.json','record_scope':'三类训练PDF、原生规则、0API'})
    if 'complex_six_original' in state['groups']:
        original=state['groups']['complex_six_original'];review=state['groups'].get('complex_six_AI')
        out['items'].append({'id':'complex-training-v1611','title':'本版6份复杂训练真实复验与AI核验','status':'原始流程'+str(original['status_counts'])+'；AI参考'+str((review or {}).get('status_counts',{})),
          'reason':'真实请求与AI参考分开。丰原药业自动跨块汇总仍失败；AI保留4个当事人视图，完整语义门禁仍待修复。零事件输出不解释为无目标事项。',
          'evidence':'reports/complex-training-AI-review-v1611.json','record_scope':'训练开发检查，非独立质量成绩'})
    out.update(version=VERSION,time=state['generated_at'],snapshot_id=state['snapshot_id'],current_summary=state)
    return out

def freeze_reports(root=None):
    root=Path(root or ROOT);s=summary(root);write(root/'reports/current-status-v1611.json',s)
    i=issues(root);write(root/'剩余问题清单.json',i);write(root/'history/remaining-issues.json',i)
    return s
