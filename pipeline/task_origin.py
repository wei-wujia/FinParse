"""Evidence-backed presentation classification; original task states stay intact."""
from functools import lru_cache
from pathlib import Path
from . import common

@lru_cache(maxsize=8)
def _registry(path,mtime,size):
    data=common.read(path)
    return {row['job_id']:row for row in data['jobs']}

def classify(job,root=None):
    path=Path(root or common.ROOT)/'config/historical-test-jobs.json'
    if not path.is_file():return {'kind':'formal'}
    try:
        info=path.stat();record=_registry(path,info.st_mtime_ns,info.st_size).get(job.get('job_id'))
    except (OSError,ValueError,KeyError,TypeError):
        return {'kind':'formal','warning':'历史任务分类配置无法读取，未自动隐藏'}
    if not record:return {'kind':'formal'}
    if common.fingerprint(job)!=record['record_fingerprint']:
        return {'kind':'formal','warning':'历史任务归类与当前记录不一致，请核对；未自动隐藏'}
    return {'kind':'historical_test','label':'历史测试任务，未生成抽取结果',
            'source':'config/historical-test-jobs.json','record_fingerprint':record['record_fingerprint']}
