import hashlib
import json
import os
import sys
import uuid
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'frozen_baseline'))
from .report_catalog import profile
VERSION = profile(ROOT)['version']

def read(path):
    for attempt in range(10):
        try:return json.loads(Path(path).read_text(encoding='utf-8-sig'))
        except PermissionError:
            if attempt==9:raise
            time.sleep(.03*(attempt+1))

def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    # Windows readers/virus scanners can briefly hold an existing file open.
    # Keep atomic replacement, retry only sharing/access contention, never
    # fall back to truncating the previous successful state.
    for attempt in range(10):
        try:
            os.replace(temp, path)
            break
        except PermissionError:
            if attempt==9:raise
            time.sleep(.03*(attempt+1))

def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

def now():
    return datetime.now(timezone.utc).isoformat()

def load_document(aid, training_only=False, include_deleted=False):
    split_file=ROOT/'config/evaluation-splits.json'
    if split_file.is_file():
        row=next((x for x in read(split_file)['documents'] if x['announcement_id']==aid),None)
        if row and (row['effective_split'] not in ('train','validation') or row['legacy_split']=='test_candidate'):
            raise PermissionError('封存或跨类型隔离公告禁止处理')
        if training_only and row and (row['effective_split']!='train' or row['legacy_split']!='train'):
            raise PermissionError('真实开发及回放仅限有效训练公告')
    meta = next((m for m in read(ROOT/'data/manifest.json') if m['announcement_id'] == aid), None)
    if not meta:
        for name in ('multitype_manifest.json','uploads_manifest.json'):
            if (ROOT/'data'/name).exists():
                meta=next((m for m in read(ROOT/'data'/name) if m['announcement_id']==aid),None)
                if meta:break
    if not meta and (ROOT/'config/工程合成样本.json').exists():
        meta=next((m for m in read(ROOT/'config/工程合成样本.json') if m['announcement_id']==aid),None)
        if meta:
            parent,parent_path=load_document(meta['parent_id'],training_only=True)
            if sha(parent_path)!=meta['parent_sha256']: raise ValueError('合成样本来源哈希不符')
    if not meta:
        raise ValueError('未知公告ID')
    if meta.get('origin')=='uploaded_development':
        from .operation_audit import states
        if not include_deleted and states(ROOT).get(aid,{}).get('removed'):raise ValueError('公告已从登记列表删除，请重新上传登记后处理；历史结果保留')
    # Packaging drafts exist in the archive; generic processing must never
    # bypass the sealed split because a process-wide environment flag is set.
    if meta['split'] not in ('train', 'validation') or (training_only and meta['split'] != 'train'):
        raise PermissionError('封存测试候选禁止进入第三阶段实验，工程样本仅限训练集')
    if meta.get('origin')=='uploaded_development' and meta.get('doc_type') not in ('pledge','bid','equity'):
        raise ValueError('公告类型待确认，请在左侧上传列表中手动选择类型后开始处理')
    path = ROOT/'data/pdfs'/meta['filename']
    if sha(path).lower() != meta['sha256'].lower():
        raise ValueError('输入PDF哈希不符')
    return meta, path

SPEC = read(ROOT/'config/字段字典_v1.2.0.json')
FIELDS = list(SPEC['event_fields'])
CONFIG = read(ROOT/'config/pipeline.json')
