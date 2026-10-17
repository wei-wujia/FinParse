"""Current release snapshot, without rewriting historical scores."""
from pathlib import Path
from .common import ROOT,read,fingerprint
from .verified_files import read
from .status_history import summary as previous_summary,report_group
from .state_projection import current,issues
def summary(root=None,run_rows=None,projection=None):
 root=Path(root or ROOT);out=previous_summary(root,run_rows=run_rows);out['version']=__import__('pipeline.report_catalog',fromlist=['profile']).profile(root)['version']
 for label,path in __import__('pipeline.report_catalog',fromlist=['profile']).profile(root).get('legacy_groups',[]):
  if (root/path).exists():out['groups'][label]=report_group(root,path)
 out['independent_extraction_quality']='未评测'
 if (root/'reports/stress-convergence-v1613.json').exists():out['stress_convergence']=read(root/'reports/stress-convergence-v1613.json')['counts']
 out['current_projection']=current(root) if projection is None else projection
 out['groups'].update(out['current_projection']['groups'])
 if out['groups']['stress_current']['available']:out['stress_convergence']=out['groups']['stress_current']['status_counts']
 out['snapshot_id']=fingerprint({k:v for k,v in out.items() if k not in ('generated_at','snapshot_id')});return out
