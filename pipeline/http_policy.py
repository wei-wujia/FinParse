"""Explicit HTTPS origin for hosted previews; loopback remains the default."""
import os
import re
from urllib.parse import urlsplit

def public_origin():
    value=os.environ.get('FINPARSE_PUBLIC_ORIGIN','').rstrip('/')
    if not value:return ''
    parsed=urlsplit(value)
    if (parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password
        or parsed.query or parsed.fragment or parsed.path or parsed.port not in (None,443)):
        raise ValueError('线上访问地址必须是完整的HTTPS站点地址，不能包含路径或凭据')
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?',parsed.hostname):
        raise ValueError('线上域名格式不正确')
    return 'https://'+parsed.netloc.lower()

def allowed_host(host,port):
    host=(host or '').lower()
    origin=public_origin()
    return host in (f'127.0.0.1:{port}',f'localhost:{port}') or bool(origin and host==urlsplit(origin).netloc)

def codespaces_public(port=8896):
    name=os.environ.get('CODESPACE_NAME','')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,99}',name):return False
    if port is None:
        match=re.fullmatch(r'https://'+re.escape(name)+r'-([0-9]{1,5})\.app\.github\.dev',public_origin())
        return bool(match and 1<=int(match[1])<=65535)
    return public_origin()==f'https://{name}-{port}.app.github.dev'

def codespaces_test_admin():
    return os.environ.get('FINPARSE_CODESPACES_TEST_ADMIN')=='1' and codespaces_public(None)

def allowed_origin(origin,host,port,browser_origin=None,fetch_site=None):
    if not allowed_host(host,port):return False
    if not origin:return True
    public=public_origin()
    # The HTTPS relay may replace Host with localhost before forwarding HTTP.
    # Trust only the explicitly configured public origin, never forwarded headers.
    expected=public or f'http://{host.lower()}'
    if origin==expected:return True
    # GitHub's relay can rewrite Origin as well as Host. The browser's custom
    # header survives that rewrite. Foreign sites cannot send this custom header
    # from a browser without CORS preflight, which this server does not allow.
    # Older browsers can omit Sec-Fetch-Site; reject an explicit foreign value.
    return bool(codespaces_public(port) and origin in (f'http://localhost:{port}',f'http://127.0.0.1:{port}')
                and browser_origin==public and fetch_site in (None,'','same-origin'))

def origin_rejection_message(browser_origin=None):
    if public_origin() and not browser_origin:
        return '跨域写入被拒绝：页面缺少来源标记，请按 Ctrl+F5 强制刷新后重试'
    if public_origin() and browser_origin!=public_origin():
        return '跨域写入被拒绝：页面地址与服务配置不一致，请使用 '+public_origin()
    return '跨域写入被拒绝：浏览器报告了不同站点来源，请从本站页面重新操作'

def cookie_security():return '; Secure' if public_origin() else ''

def bind_address():
    address=os.environ.get('FINPARSE_BIND_ADDRESS','127.0.0.1')
    if address not in ('127.0.0.1','0.0.0.0'):raise ValueError('不支持的服务绑定地址')
    if address!='127.0.0.1' and not public_origin():raise ValueError('外部访问必须先配置HTTPS站点地址')
    return address

def require_hosted_accounts(root=None):
    if not public_origin():return
    from . import access_control as access
    if not access.configured(root):raise ValueError('线上服务必须先配置管理员')
    with access.connect(root) as db:
        accounts=db.execute('SELECT username,password FROM users WHERE disabled=0').fetchall()
    for account in accounts:
        # Only reject the explicitly bundled test credentials; retain account roles.
        if account['username'] in ('admin','user') and access.password_ok(account['username'],account['password']):
            if account['username']=='admin' and codespaces_test_admin():continue
            raise ValueError('线上服务不能使用admin/admin或user/user测试密码，请在本机修改后重启')
