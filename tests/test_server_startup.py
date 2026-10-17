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

from pipeline.release_io import exclusive

ROOT=Path(__file__).resolve().parents[1]

class StartupTests(unittest.TestCase):
    def test_lock_excludes_other_process_and_releases(self):
        script="from pathlib import Path; from pipeline.release_io import exclusive; import sys\nwith exclusive(Path(sys.argv[1])): pass"
        with tempfile.TemporaryDirectory() as directory:
            with exclusive(Path(directory)):
                result=subprocess.run([sys.executable,'-B','-c',script,directory],cwd=ROOT,capture_output=True,text=True)
                self.assertNotEqual(0,result.returncode)
                self.assertIn('PermissionError',result.stderr)
            result=subprocess.run([sys.executable,'-B','-c',script,directory],cwd=ROOT,capture_output=True,text=True)
            self.assertEqual(0,result.returncode,result.stderr)

    def test_real_server_recovers_and_serves(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'source'
            shutil.copytree(ROOT,root,ignore=shutil.ignore_patterns('.git','.venv','__pycache__','data','runs','jobs','logs','cache','reports','history','quality'))
            env=os.environ.copy()
            env.pop('FINPARSE_PUBLIC_ORIGIN',None)
            env.pop('FINPARSE_BIND_ADDRESS',None)
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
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
                                return
                        except OSError:time.sleep(.2)
                    log.seek(0);self.fail('HTTP startup timed out: '+log.read())
                finally:
                    if child.poll() is None:child.terminate()
                    child.wait(timeout=10)

if __name__=='__main__':unittest.main()
