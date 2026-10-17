"""Unit HTTP surface tests supply a verified principal, not a production auth bypass.

Real login, CSRF, ownership, revocation and direct-link isolation are exercised
separately by test_access_scope, using real SQLite accounts and sessions.
"""
import contextlib,functools,tempfile
from pathlib import Path
from unittest.mock import patch
from pipeline import access_control as ac
from pipeline.common import ROOT
from app import access_routes,server_release

def verified_admin(function):
    @functools.wraps(function)
    def wrapped(*args,**kwargs):
        parent=ROOT.parent/'delivery_checks';parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='v1641-http-unit-',dir=parent) as directory:
            root=Path(directory);assert root.resolve().parent==parent.resolve()
            connect=ac.connect;enter=access_routes.enter;get=access_routes.get;post=access_routes.post
            user={'id':'isolated-unit-admin','username':'unit_admin','role':'admin','disabled':0,'must_change':0,'csrf':'','session':'unit-test'}
            def scoped(fn):
                def call(*a,**k):
                    with patch.object(access_routes,'ROOT',server_release.ROOT):return fn(*a,**k)
                return call
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch('pipeline.service.live_status',side_effect=lambda:server_release.live_status()))
                stack.enter_context(patch.object(ac,'connect',side_effect=lambda *a,**k:connect(root)))
                stack.enter_context(patch.object(ac,'authenticate',return_value=user))
                for name,fn in [('enter',enter),('get',get),('post',post)]:stack.enter_context(patch.object(access_routes,name,side_effect=scoped(fn)))
                return function(*args,**kwargs)
    return wrapped

def admin_surface(cls):
    for name,fn in list(vars(cls).items()):
        if name.startswith('test_') and callable(fn):setattr(cls,name,verified_admin(fn))
    return cls
