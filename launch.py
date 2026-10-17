"""Relocate the bundled Windows CPU runtime, then start the local app."""
import argparse,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
home=ROOT/'runtime/python';env=ROOT/'.venv'
(env/'pyvenv.cfg').write_text(f'home = {home}\ninclude-system-site-packages = false\nversion = 3.12.9\n',encoding='utf-8')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=__import__('pipeline.report_catalog',fromlist=['profile']).profile(ROOT)['port']);p.add_argument('--check',action='store_true');args=p.parse_args()
    command=[str(env/'Scripts/python.exe'),'-m','pipeline.release_doctor'] if args.check else [str(env/'Scripts/python.exe'),str(ROOT/'app/server_release.py'),'--port',str(args.port)]
    raise SystemExit(subprocess.call(command,cwd=ROOT))

