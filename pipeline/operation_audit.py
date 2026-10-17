"""Local append-only operation receipts and reversible upload visibility."""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from . import common

ACTIONS = {'/api/upload':'upload', '/api/document-type':'classify',
           '/api/document-delete':'delete', '/api/jobs':'process', '/api/resume':'resume',
           '/api/retry-pages':'retry', '/api/retrieval/build':'index'}
LABELS = {'upload':'上传登记','classify':'人工分类','delete':'删除公告','process':'创建任务',
          'resume':'续跑任务','retry':'重试解析','index':'建立索引','setup':'初始化管理员','login':'账号登录','logout':'退出登录','password':'修改密码','account_create':'创建账号','account_update':'管理账号','register':'提交注册','registration_review':'审批注册'}
LABELS.update(result_auto_repair='自动修复并复检',result_manual_repair='人工修正结果')

def database(root=None):
    return (root or common.ROOT)/'data/operation-audit.sqlite'

@contextmanager
def connect(root=None):
    path=database(root);path.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(path,timeout=30)
    c.execute('CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, body TEXT NOT NULL, previous TEXT NOT NULL, digest TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, removed INTEGER NOT NULL DEFAULT 0, title TEXT, title_source TEXT, title_page INTEGER)')
    try:
        with c:yield c
    finally:c.close()

def digest(body,previous):
    return hashlib.sha256((previous+'\n'+body).encode('utf-8')).hexdigest()

def verified(c):
    previous='';rows=[]
    for seq,body,prior,checksum in c.execute('SELECT seq,body,previous,digest FROM events ORDER BY seq'):
        if seq!=len(rows)+1 or prior!=previous or digest(body,prior)!=checksum:
            raise RuntimeError('操作审计完整性检查未通过，请保留原记录并核对')
        rows.append({**json.loads(body),'seq':seq,'digest':checksum});previous=checksum
    return rows

def append(event,root=None):
    with connect(root) as c:
        c.execute('BEGIN IMMEDIATE');rows=verified(c)
        previous=rows[-1]['digest'] if rows else ''
        body=json.dumps(event,ensure_ascii=False,sort_keys=True,separators=(',',':'))
        c.execute('INSERT INTO events(body,previous,digest) VALUES (?,?,?)',(body,previous,digest(body,previous)))

def safe(value):
    return ''.join(ch for ch in str(value or '') if ch.isprintable())[:500]

@contextmanager
def operation(action,payload,peer='127.0.0.1'):
    if not action:
        yield {};return
    context={'operation_id':uuid.uuid4().hex,'action':action,'actor':'本机用户（未认证）','peer':safe(peer),
             'subject':{k:safe(payload[k]) for k in ('id','job_id','filename','doc_type','mode','username') if k in payload}}
    from .access_control import ACTOR
    actor=ACTOR.get()
    if actor:context.update(actor=actor['username'],actor_id=actor['id'],actor_role=actor['role'],data_scope='uploads' if actor['role']=='user' else None)
    if isinstance(payload.get('ids'),list):context['subject']['ids']=[safe(x) for x in payload['ids'][:100]]
    append({**context,'time':common.now(),'outcome':'started'})
    result={}
    try:
        yield result
    except Exception as e:
        append({**context,'time':common.now(),'outcome':'denied' if isinstance(e,PermissionError) else 'failed','reason':safe(e)})
        raise
    else:
        append({**context,'time':common.now(),'outcome':'success','result':result})

def states(root=None):
    if not database(root).exists():return {}
    with connect(root) as c:
        return {r[0]:{'removed':bool(r[1]),'title':r[2],'title_source':r[3],'title_page':r[4]}
                for r in c.execute('SELECT id,removed,title,title_source,title_page FROM documents')}

def set_removed(aid,value,root=None):
    with connect(root) as c:
        c.execute('INSERT INTO documents(id,removed) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET removed=excluded.removed',(aid,int(value)))

def set_title(aid,title,source,page,root=None):
    with connect(root) as c:
        c.execute('INSERT INTO documents(id,title,title_source,title_page) VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,title_source=excluded.title_source,title_page=excluded.title_page',
                  (aid,title,source,page))

def listing(query=None,root=None,export=False):
    query=query or {}
    with connect(root) as c:rows=verified(c)
    # A missing terminal receipt remains visible as pending after interruption.
    latest={}
    for r in rows:latest[r['operation_id']]=r
    text=query.get('q','').strip().lower();action=query.get('action','');outcome=query.get('outcome','')
    selected=[r for r in sorted(latest.values(),key=lambda r:r['seq'],reverse=True) if
              (not action or r['action']==action) and (not outcome or r['outcome']==outcome) and
              (not text or text in json.dumps(r,ensure_ascii=False).lower())]
    page=max(1,int(query.get('page') or '1'));pages=max(1,(len(selected)+9)//10);page=min(page,pages)
    return {'rows':selected if export else selected[(page-1)*10:page*10], 'page':page,'pages':pages,
            'total':len(selected),'receipts':len(rows),'integrity':'verified','actions':LABELS,
            'scope':'自本版本启用后记录；旧操作未补录。本机未启用账号认证，记录不证明自然人身份。哈希链用于发现内容不一致，不是外部认证。'}
