"""Current release status with immutable earlier stages and separately labelled program replay."""
from pathlib import Path
from .common import ROOT,read,fingerprint
from .status_history import summary as previous_summary,issues as previous_issues,report_group

def summary(root=None):
    root=Path(root or ROOT);out=previous_summary(root);out['version']='1.6.12'
    for label,path in [('core_source_rules','reports/engineering-v1612.json'),('stored_response_program','reports/stored-response-replay-v1612.json'),('stress_resolved','reports/stress-convergence-v1612.json'),('complex_six_live_v1612','reports/complex-training-live-v1612.json')]:
        if (root/path).exists():out['groups'][label]=report_group(root,path)
    out['independent_extraction_quality']='未评测'
    out['notice']='原始规则、原始模型、引用修复、限定模型修复、源程序候选及AI核验分别记录；工程门禁通过不代表独立抽取质量。'
    if (root/'reports/stress-convergence-v1612.json').exists():out['stress_convergence']=read(root/'reports/stress-convergence-v1612.json')['counts']
    out['snapshot_id']=fingerprint({k:v for k,v in out.items() if k not in ('generated_at','snapshot_id')});return out

def issues(root=None):
    root=Path(root or ROOT)
    p=root/'剩余问题清单.json'
    return read(p) if p.exists() else previous_issues(root)
