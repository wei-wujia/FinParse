"""Initialize empty local storage, then run the source checkout on loopback."""
import argparse
import json
import runpy
import shutil
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent

def initialize(demo_accounts=False):
    for name in ('pipeline','retrieval','免费模型顺序_v1414','免费模型顺序_v1425'):
        target=ROOT/'config'/f'{name}.json'
        if not target.exists():shutil.copy2(target.with_name(f'{name}.example.json'),target)
    for folder in ('data/pdfs','runs','jobs','logs','cache','reports','history','retrieval','quality'):
        (ROOT/folder).mkdir(parents=True,exist_ok=True)
    seeds={'data/manifest.json':[], 'data/multitype_manifest.json':[],
           'data/uploads_manifest.json':[], 'history/index.json':{'documents':[]}}
    for name,value in seeds.items():
        target=ROOT/name
        if not target.exists():target.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')
    from pipeline import access_control as access
    access.initialize(ROOT)
    if demo_accounts and not access.configured(ROOT):
        actor=access.setup('admin','admin',ROOT)
        user=access.create_user(actor,'user','user',ROOT)
        with access.connect(ROOT) as db:
            db.execute('UPDATE users SET must_change=0 WHERE id=?',(user['id'],))
        print('已创建本地测试账号：admin/admin、user/user。现有账号不会被覆盖。',flush=True)

def main():
    parser=argparse.ArgumentParser(description='FinParse source checkout')
    parser.add_argument('--port',type=int,default=8896)
    parser.add_argument('--demo-accounts',action='store_true',help='仅在空账号库中创建 admin/admin 与 user/user')
    parser.add_argument('--init-only',action='store_true')
    args=parser.parse_args()
    initialize(args.demo_accounts)
    if args.init_only:return
    # OCR workers must use the same installed environment as the server.
    from pipeline.common import CONFIG
    CONFIG['ocr']['python']=sys.executable
    sys.argv=[str(ROOT/'app/server_release.py'),'--port',str(args.port)]
    runpy.run_path(sys.argv[0],run_name='__main__')

if __name__=='__main__':main()
