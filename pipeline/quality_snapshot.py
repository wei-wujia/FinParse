"""Read-only metrics snapshots with background rechecks and pinned exports."""
import copy
import re
import threading
from pathlib import Path
from .common import ROOT,read,write,now,fingerprint,VERSION
from . import quality_metrics

_lock=threading.RLock()
_states={}

def filters(doc_type,mode):
    if doc_type not in ('','pledge','bid','equity') or mode not in ('',*quality_metrics.MODES):raise ValueError('无效指标筛选')
    return {'doc_type':doc_type,'mode':mode}

def _paths(root,selected):
    key=fingerprint(selected)
    return root/'quality/snapshots'/(key+'.json'),root/'quality/snapshot-history'

def _record(root,data):
    record_id=fingerprint(data)
    history=root/'quality/snapshot-history'/(record_id+'.json')
    if not history.exists():write(history,data)
    return {'record_id':record_id,'snapshot_id':data['snapshot_id'],'snapshot_version':data['version'],
            'checked_at':data['generated_at'],'data':data}

def _saved(root,selected):
    path,_=_paths(root,selected)
    if path.is_file():
        try:
            value=read(path)
            if value['data']['filters']==selected and fingerprint(value['data'])==value['record_id']:return value
        except (OSError,ValueError,KeyError,TypeError):pass
    # This is a labelled historical verified snapshot, never a new-version
    # verdict. Only identical filters may be seeded from the prior release.
    seed=root/'reports/current-quality.json'
    if selected=={'doc_type':'','mode':''} and seed.is_file():
        data=read(seed)
        if data.get('filters')==selected and data.get('independent_accuracy') is None:
            return _record(root,data)
    return None

def _work(root,selected,key,token):
    try:
        data=quality_metrics.summary(**selected,root=root)
        record=_record(root,data)
        path,_=_paths(root,selected);write(path,record)
        with _lock:
            if _states[key]['token']==token:
                _states[key].update(state='ready',finished_at=now(),record=record,error=None)
    except Exception as exc:
        with _lock:
            if _states[key]['token']==token:_states[key].update(state='failed',finished_at=now(),error=str(exc))

def view(doc_type='',mode='',root=None,refresh=True):
    root=Path(root or ROOT);selected=filters(doc_type,mode);key=(str(root.resolve()),doc_type,mode)
    with _lock:
        current=_states.get(key)
        saved=current.get('record') if current else _saved(root,selected)
        if refresh and (not current or current['state']!='checking'):
            token=now();current={'state':'checking','token':token,'started_at':token,'record':saved,'error':None}
            _states[key]=current
            threading.Thread(target=_work,args=(root,selected,key,token),daemon=True,name='quality-recheck').start()
        if current is None:current={'state':'idle','record':saved,'error':None}
        record=copy.deepcopy(current.get('record'))
        verification={k:current.get(k) for k in ('state','started_at','finished_at','error')}
    verification.update(current_version=VERSION,snapshot_version=record.get('snapshot_version') if record else None,
                        snapshot_checked_at=record.get('checked_at') if record else None,
                        is_current_recheck=verification['state']=='ready' and record is not None and record['snapshot_version']==VERSION)
    return {'record':record,'verification':verification,'filters':selected,
            'current_usage':quality_metrics.ledger_summary(root/'runs/free_token_ledger.sqlite','generative'),
            'notice':'快照注明版本及时间；checking期间不代表本版已复检。ready仅表示复检结束，未通过状态仍保留。',
            'independent_accuracy':None,'new_real_API_requests':0}

def exported(record_id,doc_type='',mode='',root=None):
    root=Path(root or ROOT);selected=filters(doc_type,mode)
    if not isinstance(record_id,str) or not re.fullmatch('[0-9a-f]{64}',record_id):raise ValueError('无效快照ID')
    path=root/'quality/snapshot-history'/(record_id+'.json')
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()/'quality') or path.resolve().parent!=(root/'quality/snapshot-history').resolve():raise ValueError('非法快照路径')
    data=read(path)
    if fingerprint(data)!=record_id or data['filters']!=selected:raise ValueError('快照内容或筛选不匹配')
    return data
