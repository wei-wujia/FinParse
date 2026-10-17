"""Per-operation immutable source lookup cache; never shared between runs."""
from contextvars import ContextVar
from functools import wraps
from contextlib import contextmanager
_cache=ContextVar('source_lookups',default=None)

@contextmanager
def session():
    token=_cache.set({})
    try:yield
    finally:_cache.reset(token)

def source_lookup(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        cache=_cache.get()
        doc=next((a for a in args if isinstance(a,dict) and 'pages' in a),None)
        if cache is None or doc is None or kwargs:return fn(*args,**kwargs)
        other=tuple(a for a in args if a is not doc)
        if not all(isinstance(a,(str,int,float,bool,type(None))) for a in other):return fn(*args,**kwargs)
        key=(fn.__module__,fn.__name__,id(doc),other)
        if key not in cache:
            if len(cache)>5000:return fn(*args,**kwargs)
            cache[key]=(doc,fn(*args))
        return cache[key][1]
    return wrapped
