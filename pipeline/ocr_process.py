"""Persistent, isolated CPU OCR worker with bounded initialization and requests."""
import atexit
import copy
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid
import psutil
from .common import ROOT, read, write, now


class OCRFailure(RuntimeError):
    def __init__(self, code, detail, folder=None):
        self.code, self.folder = code, str(folder or '')
        super().__init__(detail)


class OCRProcess:
    def __init__(self, config, worker_module='pipeline.ocr_worker'):
        self.config = copy.deepcopy(config)
        self.worker_module = worker_module
        self.process = None
        self.folder = None
        self.log = None
        self.lock = threading.RLock()
        self.ready = None
        atexit.register(self.close)

    def _wait(self, path, seconds, stage):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if path.exists(): return read(path)
            if self.process.poll() is not None:
                code = self.process.returncode
                folder = self.folder
                self.close()
                raise OCRFailure('worker_crash', f'{stage}: worker exited {code}', folder)
            time.sleep(.08)
        folder = self.folder
        self.close()
        raise OCRFailure('timeout', f'{stage} exceeded {seconds:.1f}s', folder)

    def start(self, timeout=None):
        with self.lock:
            if self.process is not None and self.process.poll() is None: return self.ready
            self.close()
            self.folder = ROOT / 'runs/ocr_workers' / uuid.uuid4().hex
            self.folder.mkdir(parents=True)
            write(self.folder/'config.json', self.config)
            write(self.folder/'session.json', {'created_at':now(), 'config':self.config,
                'parent_pid':os.getpid(),'parent_created':psutil.Process().create_time()})
            python = ROOT / self.config['python']
            if not python.is_file(): raise OCRFailure('missing_environment', str(python), self.folder)
            self.log = (self.folder/'worker.log').open('w', encoding='utf-8')
            env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8',
                       OMP_NUM_THREADS=str(self.config['cpu_threads']),
                       MKL_NUM_THREADS=str(self.config['cpu_threads']),
                       OPENBLAS_NUM_THREADS=str(self.config['cpu_threads']))
            # OCR subprocesses never receive model API credentials.
            env.pop('DASHSCOPE_API_KEY', None)
            self.process = subprocess.Popen([str(python), '-u', '-m', self.worker_module,
                '--job-dir', str(self.folder)], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                stdout=self.log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            budget=self.config['init_timeout_seconds'] if timeout is None else min(timeout,self.config['init_timeout_seconds'])
            self.ready = self._wait(self.folder/'ready.json', budget, 'initialization')
            if self.ready['status'] != 'ready':
                message = self.ready.get('error', 'initialization failed'); self.close()
                raise OCRFailure('initialization_failed', message, self.folder)
            return self.ready

    def predict(self, image, page_budget=None):
        with self.lock:
            budget = self.config['page_timeout_seconds'] if page_budget is None else page_budget
            if budget <= 0: raise OCRFailure('timeout', 'No page budget remains', self.folder)
            tick=time.monotonic()
            # Restart after a crash is part of the remaining page budget;
            # it cannot silently grant another 180 seconds for initialization.
            ready = self.start(timeout=budget)
            rid = uuid.uuid4().hex
            request = self.folder / f'{rid}.request.json'
            write(request, {'id':rid, 'image':str(Path(image).resolve())})
            budget -= time.monotonic()-tick
            if budget <= 0: raise OCRFailure('timeout', 'No page budget remains', self.folder)
            result = self._wait(self.folder/f'{rid}.response.json', budget, 'page recognition')
            result.update(worker_session=str(self.folder.relative_to(ROOT)), initialization=ready)
            if result['status'] == 'failed':
                raise OCRFailure('inference_failed', result.get('error', 'OCR failed'), self.folder)
            return result

    def close(self):
        with self.lock:
            if self.process is not None:
                if self.process.poll() is None:
                    self.process.terminate()
                    try: self.process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        self.process.kill(); self.process.wait(timeout=3)
                self.process = None
            if self.log is not None: self.log.close(); self.log = None
