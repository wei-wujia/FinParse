"""Exercise real recovery and HTTP startup without production data or models."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import urllib.error

from pipeline.release_io import exclusive

ROOT=Path(__file__).resolve().parents[1]

class StartupTests(unittest.TestCase):
    def test_lock_excludes_other_process_and_releases(self):
        script="from pathlib import Path; from pipeline.release_io import exclusive; import sys\nwith exclusive(Path(sys.argv[1])): pass"
        with tempfile.TemporaryDirectory() as directory:
            with exclusive(Path(directory)):
                result=subprocess.run([sys.executable,'-B','-c',script,directory],cwd=ROOT,capture_output=True,text=True,errors='replace')
                self.assertNotEqual(0,result.returncode)
                self.assertIn('PermissionError',result.stderr)
            result=subprocess.run([sys.executable,'-B','-c',script,directory],cwd=ROOT,capture_output=True,text=True,errors='replace')
            self.assertEqual(0,result.returncode,result.stderr)

    def test_real_server_recovers_and_serves(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'source'
            shutil.copytree(ROOT,root,ignore=shutil.ignore_patterns('.git','.venv','__pycache__','data','runs','jobs','logs','cache','reports','history','quality'))
            env=os.environ.copy()
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            public=f'https://finparse-startup-{port}.app.github.dev'
            env['FINPARSE_PUBLIC_ORIGIN']=public
            env['FINPARSE_BIND_ADDRESS']='0.0.0.0'
            env['CODESPACE_NAME']='finparse-startup'
            env['FINPARSE_CODESPACES_TEST_ADMIN']='1'
            env.pop('FINPARSE_ADMIN_PASSWORD',None)
            bootstrap='''from deploy_codespaces import initialize_admin,reset_test_admin
from pipeline import access_control as access
initialize_admin()
_,_,user=access.login('admin','admin','test')
access.change_password(user,'admin','temporary-test-password')
token,_,_=access.login('admin','temporary-test-password','test')
reset_test_admin()
assert access.authenticate(access.COOKIE+'='+token) is None
access.login('admin','admin','test')
'''
            subprocess.run([sys.executable,'-B','-c',bootstrap],cwd=root,env=env,check=True,capture_output=True)
            with (Path(directory)/'startup.log').open('w+') as log:
                child=subprocess.Popen([sys.executable,'-B','-u','run_source.py','--port',str(port)],cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT)
                try:
                    for _ in range(100):
                        if child.poll() is not None:
                            log.seek(0);self.fail(log.read())
                        try:
                            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/auth/me',timeout=1) as response:
                                self.assertEqual(200,response.status)
                                self.assertIn('initialized',json.load(response))
                                break
                        except OSError:time.sleep(.2)
                    else:
                        log.seek(0);self.fail('HTTP startup timed out: '+log.read())
                    password=(root/'data/initial-admin.txt').read_text(encoding='utf-8').split('password: ',1)[1].strip()
                    self.assertEqual('admin',password)
                    payload=json.dumps({'username':'admin','password':password}).encode()
                    for host in (f'127.0.0.1:{port}',f'localhost:{port}',f'finparse-startup-{port}.app.github.dev'):
                        for origin in (public,'https://evil.test'):
                            request=urllib.request.Request(f'http://127.0.0.1:{port}/api/auth/login',data=payload,headers={'Origin':origin,'Host':host,'Content-Type':'application/json','X-FinParse':'1'})
                            if origin==public:
                                try:response=urllib.request.urlopen(request,timeout=5)
                                except urllib.error.HTTPError as error:self.fail(host+': '+error.read().decode('utf-8'))
                                with response:
                                    self.assertEqual(200,response.status)
                                    self.assertEqual('admin',json.load(response)['user']['username'])
                                    self.assertIn('; Secure',response.headers.get('Set-Cookie',''))
                            else:
                                with self.assertRaises(urllib.error.HTTPError) as caught:urllib.request.urlopen(request,timeout=5)
                                self.assertEqual(403,caught.exception.code)
                                self.assertIn('跨域写入被拒绝',caught.exception.read().decode('utf-8'))
                    # Simulate the relay rewriting Origin to localhost. This
                    # branch requires the custom header; older browsers may
                    # omit Sec-Fetch-Site but may not report cross-site.
                    headers={'Origin':f'http://localhost:{port}','Host':f'localhost:{port}','Content-Type':'application/json','X-FinParse':'1','X-FinParse-Origin':public,'Sec-Fetch-Site':'same-origin'}
                    request=urllib.request.Request(f'http://127.0.0.1:{port}/api/auth/login',data=payload,headers=headers)
                    with urllib.request.urlopen(request,timeout=5) as response:self.assertEqual(200,response.status)
                    for key in ('X-FinParse-Origin','Sec-Fetch-Site'):
                        missing=dict(headers);missing.pop(key)
                        request=urllib.request.Request(f'http://127.0.0.1:{port}/api/auth/login',data=payload,headers=missing)
                        if key=='Sec-Fetch-Site':
                            with urllib.request.urlopen(request,timeout=5) as response:self.assertEqual(200,response.status)
                        else:
                            with self.assertRaises(urllib.error.HTTPError) as caught:urllib.request.urlopen(request,timeout=5)
                            self.assertEqual(403,caught.exception.code)
                            self.assertIn('Ctrl+F5',caught.exception.read().decode('utf-8'))
                    preflight=urllib.request.Request(f'http://127.0.0.1:{port}/api/auth/login',method='OPTIONS',headers={'Origin':'https://evil.test','Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'X-FinParse-Origin,Content-Type'})
                    with self.assertRaises(urllib.error.HTTPError) as caught:urllib.request.urlopen(preflight,timeout=5)
                    self.assertEqual(501,caught.exception.code)
                    self.assertIsNone(caught.exception.headers.get('Access-Control-Allow-Origin'))
                    request=urllib.request.Request(f'http://127.0.0.1:{port}/api/auth/me?origin_check=1',headers=headers)
                    with urllib.request.urlopen(request,timeout=5) as response:
                        diagnostics=json.load(response)['origin_check']
                        self.assertEqual(public,diagnostics['configured_origin'])
                        self.assertEqual(headers['Origin'],diagnostics['received']['Origin'])
                finally:
                    if child.poll() is None:child.terminate()
                    child.wait(timeout=10)

if __name__=='__main__':unittest.main()
