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

def allowed_origin(origin,host,port):
    if not allowed_host(host,port):return False
    if not origin:return True
    public=public_origin()
    # The HTTPS relay may replace Host with localhost before forwarding HTTP.
    # Trust only the explicitly configured public origin, never forwarded headers.
    expected=public or f'http://{host.lower()}'
    return origin==expected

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
            raise ValueError('线上服务不能使用admin/admin或user/user测试密码，请在本机修改后重启')
