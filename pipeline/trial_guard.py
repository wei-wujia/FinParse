"""Persistent bounded v1.3.5 trial. History and uncertain reservations remain charged."""
import sqlite3,threading
from contextlib import closing
from .common import ROOT,now,write,read,load_document
from .provider import BailianClient
LOCK=threading.Lock()
def configure(ids):
    for aid in ids:load_document(aid,training_only=True)
    if len(ids)!=3 or len(set(ids))!=3:raise ValueError('必须明确限定三份训练公告')
    path=ROOT/'config/真实验收范围_v1.3.5.json'
    if path.exists() and read(path)['ids']!=ids:raise ValueError('真实验收范围已冻结')
    if not path.exists():write(path,{'ids':ids,'max_documents':3,'max_requests':6,'max_per_document':2,'approved_base_url':read(ROOT/'config/免费模型顺序_v1425.json').get('approved_base_url',''),'quota_baseline':1000000,'quota_snapshot':'2026-09-28用户报告原基准，非实时余额'})
def request(doc,messages,fmt,kind):
    aid=doc['document']['announcement_id'];load_document(aid,training_only=True)
    active=ROOT/'config/真实验收范围_v1.3.6.json'
    policy=read(active if active.exists() else ROOT/'config/真实验收范围_v1.3.5.json')
    if aid not in policy['ids']:raise PermissionError('本版真实验收仅限冻结训练公告')
    dbfile=ROOT/'runs'/('v136_trial.sqlite' if active.exists() else 'v135_trial.sqlite')
    dbfile.parent.mkdir(parents=True,exist_ok=True)
    with LOCK,closing(sqlite3.connect(dbfile)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS attempts(id INTEGER PRIMARY KEY, aid TEXT, kind TEXT, time TEXT, state TEXT)')
        db.execute('BEGIN IMMEDIATE')
        rows=db.execute("SELECT aid,kind FROM attempts WHERE state!='blocked_no_http'").fetchall()
        if kind not in ('main','repair','identity') or kind=='identity' and not policy.get('allow_identity_stage'):raise PermissionError('该请求阶段未授权')
        if kind in ('main','identity') and any(a==aid and k==kind for a,k in rows):raise PermissionError('本公告该独立阶段只允许一次新请求')
        if len(rows)>=policy['max_requests'] or sum(a==aid for a,k in rows)>=policy.get('max_per_document',2) or kind=='repair' and any(a==aid and k=='repair' for a,k in rows):raise PermissionError('达到本版请求数或每份一次修复上限')
        cur=db.execute('INSERT INTO attempts(aid,kind,time,state) VALUES(?,?,?,?)',(aid,kind,now(),'pending'));attempt=cur.lastrowid;db.commit()
    try:
        result=BailianClient().request(messages,fmt)
        state='completed'
        return result
    except PermissionError:
        state='blocked_no_http';raise
    except Exception:
        state='failed_after_reservation';raise
    finally:
        with closing(sqlite3.connect(dbfile)) as db:
            with db:db.execute('UPDATE attempts SET state=? WHERE id=?',(state,attempt))
