"""Inherited administrative decisions plus current run links; never model input."""
import copy
from .common import ROOT,read,write,sha,now

def build():
    prior=ROOT/'reports/issue-closure-v169.json'
    out=copy.deepcopy(read(prior))
    runs={r['announcement_id']:r for r in read(ROOT/'reports/engineering-v1610.json')['runs']}
    for row in out['omissions']:
        run=runs.get(row['announcement_id'])
        if not run:continue
        result_path=ROOT/'runs'/run['run_id']/'result.json'
        result=read(result_path)
        row['latest_development_run']={'run_id':run['run_id'],'status':run['status'],
            'result':result_path.relative_to(ROOT).as_posix(),'sha256':sha(result_path),
            'event_ids':[e['record_id'] for e in result['events']],
            'notice':'最新源规则运行单列；旧逐项裁定保留，不据此改写为新模型成绩'}
    out.update(version='1.6.10',time=now(),inherited_decisions={'path':prior.relative_to(ROOT).as_posix(),
        'sha256':sha(prior),'not_new_human_annotation':True},
        notice='旧230项、质押14项和历史37条裁定保留；新版源规则运行另列。证据不足不推定解决；不产生独立准确率。')
    assert [len(out[k]) for k in ('omissions','pledge14','historical37')]==[230,14,37]
    write(ROOT/'reports/issue-closure-v1610.json',out)
    return out
