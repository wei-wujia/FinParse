"""One current-state projection for HTTP, reports and exports.

Snapshots retain their own scope, version, stage and timestamp. They are never
summed across overlapping cohorts or substituted for raw-model performance.
"""
import copy
from pathlib import Path
from .common import ROOT, read, fingerprint
from .verified_files import read
from .status_history import report_group

from .report_catalog import groups as report_groups, profile
REGISTRY=tuple(report_groups())


def current(root=None):
 root=Path(root or ROOT)
 from .evidence_followup import records
 followups=records(root)
 groups={};pending=[]
 for key,filename,scope,stage in report_groups(root):
  relative='reports/'+filename
  g=report_group(root,relative)
  g.update(scope=scope,stage=stage)
  if g['available']:
   report=read(root/relative)
   g.update(version=report.get('version'),recorded_at=report.get('time'),status_counts_basis='该范围及阶段报告登记状态；不是原始模型准确率')
   if key.startswith('complex_live_'):
    from collections import Counter
    rows=report.get('runs',[])
    g['stage_status_counts']={stage:dict(Counter(r['stage_statuses'][stage]['status'] for r in rows if stage in r.get('stage_statuses',{}))) for stage in ('raw_model','reference_repaired','model_repaired','source_program','final')}
    g['new_API_calls']=report.get('new_API_calls',0)
   if report.get('stage_status_counts'):
    g['stage_status_counts']=copy.deepcopy(report['stage_status_counts'])
   if key=='stress_current':
    for row in report.get('documents',[]):
     if row.get('status')=='completed':continue
     triage_path=root/'runs'/row['run_id']/'failure-triage.json'
     triage=read(triage_path) if triage_path.is_file() else {}
     pending.append({**{k:row.get(k) for k in ('announcement_id','run_id','doc_type','status')},'version':report.get('version'),'scope':scope,'stage':stage,'recorded_at':g['recorded_at'],'issues':triage.get('issues',[]),'follow_up':followups.get(row['announcement_id'])})
  groups[key]=g
 value={'version':profile(root)['version'],'groups':groups,'pending_stress':pending,'independent_extraction_quality':'未评测','notice':'范围有重叠，分开展示；原始模型与程序候选不互相替代。'}
 value['projection_id']=fingerprint(value)
 return value


def issues(root=None,run_rows=None):
 root=Path(root or ROOT)
 original=read(root/'剩余问题清单.json') if (root/'剩余问题清单.json').exists() else {'items':[]}
 out=copy.deepcopy(original)
 projection=current(root)
 for item in out.get('items',[]):
  item['historical_record']=copy.deepcopy(item)
  item['record_scope']='历史原记录；当前状态见统一投影'
  item['status']='历史记录：'+str(item.get('status',''))
 for key,g in projection['groups'].items():
  if not g['available']:continue
  out.setdefault('items',[]).append({'id':'current-'+key,'title':g['scope']+' · '+g['stage'],'status':str(g['status_counts']),
   'reason':f"{g['documents']}份／{g['events']}条事件；独立抽取质量未评测。",'evidence':g['source'],
   'record_scope':g['scope'],'stage':g['stage'],'version':g['version'],'updated_at':g['recorded_at'],'projection_id':projection['projection_id']})
 out.update(version=profile(root)['version'],current_projection=projection,projection_id=projection['projection_id'])
 from .release_status import summary
 out['current_summary']=summary(root,run_rows=run_rows,projection=projection)
 return out
