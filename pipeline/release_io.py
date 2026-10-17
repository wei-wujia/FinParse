import copy,os
from contextlib import contextmanager
from .common import CONFIG
@contextmanager
def exclusive(folder):
    if os.name=='nt':import msvcrt
    else:import fcntl
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/'execution.lock').open('a+b') as f:
        f.seek(0,2)
        if f.tell()==0:f.write(b'0');f.flush()
        f.seek(0)
        try:
            if os.name=='nt':msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise PermissionError('同一公告已有处理进程，拒绝并发请求')
        try:yield
        finally:
            f.seek(0)
            if os.name=='nt':msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(f.fileno(),fcntl.LOCK_UN)
def no_secrets(value):
    key=os.environ.get(CONFIG['llm']['api_key_env'],'')
    def walk(v):
        if isinstance(v,str):return v.replace(key,'[REDACTED_API_KEY]') if key else v
        if isinstance(v,list):return [walk(x) for x in v]
        if isinstance(v,dict):return {k:walk(x) for k,x in v.items()}
        return v
    return walk(copy.deepcopy(value))
