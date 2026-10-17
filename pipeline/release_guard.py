"""Apply frozen cross-type effective splits and immutable source policy."""
from .common import ROOT,read,load_document

def eligible(aid, live=False, include_deleted=False):
    p=read(ROOT/'config/evaluation-splits.json')
    r=next((r for r in p['documents'] if r['announcement_id']==aid),None)
    if r and (r['effective_split'] not in ('train','validation') or r['legacy_split']=='test_candidate'):
        raise PermissionError('封存或跨类型隔离公告禁止进入开发处理')
    if live and r and (r['effective_split']!='train' or r['legacy_split']!='train'):
        raise PermissionError('真实开发调用仅限有效训练公告')
    meta,path=load_document(aid,training_only=live,include_deleted=include_deleted)
    if not path.is_file():raise FileNotFoundError('此公告未包含在运行包中，请使用已附样本或上传新的开发PDF')
    return meta,path

def install():
    """Compatibility only. The common document loader enforces the boundary."""
    return eligible
