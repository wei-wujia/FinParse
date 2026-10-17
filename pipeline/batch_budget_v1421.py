"""Cross-process atomic HTTP limit at reservation, before any network request."""
import sqlite3,uuid
from contextlib import contextmanager,closing
from functools import wraps
from .common import ROOT,read,now
from .free_model_pool import FreeModelClient,PoolUnavailable

def reserve(client,tokens,baseline,max_calls):
    db=client.root/'runs/free_token_ledger.sqlite';db.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(db,timeout=30)) as con, con:
        con.execute('BEGIN IMMEDIATE')
        con.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY,time TEXT,model TEXT,reserved_tokens INTEGER,actual_tokens INTEGER,state TEXT)')
        current={r[0] for r in con.execute('SELECT id FROM requests')}
        if len(current-set(baseline))>=max_calls:
            raise PoolUnavailable('共享批次HTTP上限已达到；拒绝发送，不扩大免费或付费请求')
        rid=uuid.uuid4().hex
        con.execute('INSERT INTO requests VALUES (?,?,?,?,?,?)',(rid,now(),client.model,tokens,None,'uncertain'))
        return rid

@contextmanager
def shared_limit(baseline,max_calls):
    original=FreeModelClient.reserve
    FreeModelClient.reserve=lambda client,tokens:reserve(client,tokens,baseline,max_calls)
    try:yield
    finally:FreeModelClient.reserve=original

def guard_main(fn):
    @wraps(fn)
    def wrapper(*args,**kwargs):
        report=read(ROOT/'reports/v1421/扩大训练真实复验.json')
        with shared_limit(report['baseline_ledger_ids'],report['max_HTTP_calls']):return fn(*args,**kwargs)
    return wrapper
