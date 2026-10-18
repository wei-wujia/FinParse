"""Start a GitHub Codespaces preview with separate, private local state."""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parent

def codespaces_origin(environ,port=8896):
    name=environ.get('CODESPACE_NAME','')
    domain=environ.get('GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN','app.github.dev')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,99}',name):raise ValueError('需要在GitHub Codespaces中启动')
    if domain!='app.github.dev':raise ValueError('未登记的Codespaces访问域名')
    return f'https://{name}-{port}.{domain}'

def initialize_admin(root=ROOT):
    from run_source import initialize
    if Path(root).resolve()!=ROOT:raise ValueError('部署根目录不符')
    initialize(demo_accounts=False)
    from pipeline import access_control as access
    if not access.configured(ROOT):
        from pipeline.http_policy import codespaces_test_admin
        password=os.environ.get('FINPARSE_ADMIN_PASSWORD') or ('admin' if codespaces_test_admin() else secrets.token_urlsafe(24))
        if not codespaces_test_admin() and (password in ('admin','user') or len(password)<12):raise ValueError('线上初始管理员密码需至少12字符，不能使用测试密码')
        # This bound applies only to the cloud bootstrap secret, not user password forms.
        path=ROOT/'data/initial-admin.txt'
        descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(descriptor,'w',encoding='utf-8') as output:output.write('username: admin\npassword: '+password+'\n')
        access.setup('admin',password,ROOT)
    from pipeline.http_policy import require_hosted_accounts
    require_hosted_accounts(ROOT)

def reset_test_admin():
    from pipeline import access_control as access,operation_audit as audit
    from pipeline.http_policy import codespaces_test_admin
    if not codespaces_test_admin():raise ValueError('此操作仅限已配置的Codespaces测试服务')
    encoded=access.password_hash('admin')
    with access.connect(ROOT) as db:
        row=db.execute("SELECT * FROM users WHERE username='admin' AND role='admin'").fetchone()
        if not row:raise ValueError('未找到测试管理员，不修改其他账号')
        db.execute('UPDATE users SET password=?,must_change=0,disabled=0 WHERE id=?',(encoded,row['id']))
        db.execute('DELETE FROM sessions WHERE user_id=?',(row['id'],))
        db.execute("DELETE FROM failures WHERE key LIKE 'admin|%'")
    with access.actor_context(dict(row)),audit.operation('password',{'source':'codespaces-test-admin-reset'}):pass
    path=ROOT/'data/initial-admin.txt'
    descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(descriptor,'w',encoding='utf-8') as output:output.write('username: admin\npassword: admin\n')

def healthy(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/auth/me',timeout=2) as response:
            body=json.load(response)
            return response.status==200 and body.get('initialized') is True
    except (OSError,ValueError):return False

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--share',action='store_true',help='公开转发端口；应用登录和审批保持有效')
    parser.add_argument('--restart',action='store_true',help='重新启动本脚本管理的服务以加载更新')
    parser.add_argument('--reset-admin-password',action='store_true',help='将测试管理员密码重置为admin并撤销其旧会话')
    args=parser.parse_args();port=8896
    origin=codespaces_origin(os.environ,port)
    os.environ['FINPARSE_PUBLIC_ORIGIN']=origin
    os.environ['FINPARSE_BIND_ADDRESS']='0.0.0.0'
    os.environ['FINPARSE_CODESPACES_TEST_ADMIN']='1'
    initialize_admin()
    if args.reset_admin_password:reset_test_admin()
    state=ROOT/'data/codespaces-service.json'
    import psutil
    previous=json.loads(state.read_text()) if state.exists() else None
    running=False
    if previous:
        try:
            process=psutil.Process(previous['pid'])
            running=abs(process.create_time()-previous['created'])<.01 and healthy(port)
        except (psutil.Error,KeyError,ValueError):pass
    if running and args.restart:
        if Path(process.cwd()).resolve()!=ROOT or 'run_source.py' not in process.cmdline():
            raise RuntimeError('服务进程身份不符，未重启')
        for pattern in ('jobs/*/job.json','runs/*/run.json'):
            for path in ROOT.glob(pattern):
                if json.loads(path.read_text(encoding='utf-8')).get('status')=='running':
                    raise RuntimeError('仍有处理任务运行，请等待完成后重启')
        process.terminate()
        process.wait(timeout=15)
        running=False
    if not running:
        if healthy(port):raise RuntimeError('8896端口已有未知服务，未覆盖')
        log=(ROOT/'logs/codespaces-service.log').open('a',encoding='utf-8',buffering=1)
        child=subprocess.Popen([sys.executable,'-B','-u','run_source.py','--port',str(port)],cwd=ROOT,
                               env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        created=psutil.Process(child.pid).create_time()
        state.write_text(json.dumps({'pid':child.pid,'created':created,'origin':origin}),encoding='utf-8')
        for _ in range(30):
            if healthy(port):break
            if child.poll() is not None:raise RuntimeError('服务启动失败，请查看logs/codespaces-service.log')
            time.sleep(1)
        else:raise RuntimeError('服务启动超时，请查看运行日志')
    print('FinParse 已启动：'+origin,flush=True)
    print('初始管理员凭据只保存在 data/initial-admin.txt；不会写入Git或公开日志。',flush=True)
    print('Codespaces停止或休眠时网址不可用；删除Codespaces前请导出并备份业务数据。',flush=True)
    if args.share:
        command=['gh','codespace','ports','visibility',f'{port}:public','--codespace',os.environ['CODESPACE_NAME']]
        try:
            result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=45)
            if result.returncode==0:print('8896端口已公开，访问者仍需FinParse账号登录。',flush=True)
            else:print('自动公开端口未获GitHub授权，请在Ports面板把8896的Port Visibility设为Public。',flush=True)
        except (OSError,subprocess.TimeoutExpired):print('请在Codespaces的Ports面板把8896设为Public，以允许其他人访问。',flush=True)

if __name__=='__main__':main()
