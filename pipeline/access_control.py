"""Authenticated roles and additive provenance for the shared upload workspace."""
import base64,contextlib,contextvars,hashlib,hmac,json,re,secrets,sqlite3,time,uuid
from http.cookies import SimpleCookie
from pathlib import Path
from . import common

ACTOR=contextvars.ContextVar('finparse_actor',default=None)
COOKIE='finparse_session'
HASH_LOCK=__import__('threading').BoundedSemaphore(2)
class AccessError(PermissionError):
    def __init__(self,message,status=403):super().__init__(message);self.status=status

@contextlib.contextmanager
def connect(root=None):
    root=Path(root or common.ROOT);path=root/'data/access-control.sqlite';path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=30);db.row_factory=sqlite3.Row
    db.executescript('''CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,username TEXT UNIQUE COLLATE NOCASE,password TEXT,role TEXT,disabled INTEGER DEFAULT 0,must_change INTEGER DEFAULT 0,created_at REAL);
    CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id TEXT,csrf TEXT,created_at REAL,last_seen REAL);
    CREATE TABLE IF NOT EXISTS failures(key TEXT PRIMARY KEY,count INTEGER,first_at REAL);
    CREATE TABLE IF NOT EXISTS registrations(id TEXT PRIMARY KEY,username TEXT COLLATE NOCASE,password TEXT,status TEXT,created_at REAL,reviewed_at REAL,reviewed_by TEXT,user_id TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS registration_pending_name ON registrations(username COLLATE NOCASE) WHERE status='pending';
    CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY,owner_id TEXT,legacy INTEGER,registered_at REAL);
    CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,owner_id TEXT,scope TEXT);
    CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,owner_id TEXT,scope TEXT);
    CREATE TABLE IF NOT EXISTS migrations(name TEXT PRIMARY KEY,time REAL);''')
    try:
        with db:yield db
    finally:db.close()

def initialize(root=None):
    root=Path(root or common.ROOT)
    with connect(root) as db:
        if db.execute("SELECT 1 FROM migrations WHERE name='legacy-uploads'").fetchone():return
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM migrations WHERE name='legacy-uploads'").fetchone():return
        path=root/'data/uploads_manifest.json'
        for d in common.read(path) if path.exists() else []:
            db.execute('INSERT OR IGNORE INTO documents VALUES (?,?,?,?)',(d['announcement_id'],None,1,time.time()))
        db.execute("INSERT INTO migrations VALUES ('legacy-uploads',?)",(time.time(),))

def password_hash(value):
    if not isinstance(value,str) or not 1<=len(value)<=128:raise ValueError('密码不能为空，且不能超过128个字符')
    salt=secrets.token_bytes(16)
    with HASH_LOCK:key=hashlib.scrypt(value.encode(),salt=salt,n=131072,r=8,p=1,maxmem=256*1024*1024,dklen=32)
    return 'scrypt$'+base64.b64encode(salt).decode()+'$'+base64.b64encode(key).decode()

def password_ok(value,encoded):
    if not isinstance(value,str) or len(value)>128:return False
    try:
        _,salt,stored=encoded.split('$')
        with HASH_LOCK:key=hashlib.scrypt(value.encode(),salt=base64.b64decode(salt),n=131072,r=8,p=1,maxmem=256*1024*1024,dklen=32)
        return hmac.compare_digest(key,base64.b64decode(stored))
    except (ValueError,TypeError):return False

def public_user(row):return {k:row[k] for k in ('id','username','role','disabled','must_change')}
def configured(root=None):
    with connect(root) as db:return bool(db.execute('SELECT 1 FROM users LIMIT 1').fetchone())
def admin(user):return bool(user and user['role']=='admin')
def require_admin(user):
    if not admin(user):raise AccessError('仅管理员可访问')
def username(value):
    if not isinstance(value,str) or not re.fullmatch('[A-Za-z0-9_]{3,32}',value):raise ValueError('账号需为3至32位字母、数字或下划线')
    return value.lower()

def setup(name,password,root=None):
    encoded=password_hash(password);name=username(name)
    with connect(root) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM users LIMIT 1').fetchone():raise AccessError('管理员已初始化')
        uid=uuid.uuid4().hex;db.execute('INSERT INTO users VALUES (?,?,?,?,0,0,?)',(uid,name,encoded,'admin',time.time()))
    return {'id':uid,'username':name,'role':'admin'}

def register(name,password,peer,root=None):
    name=username(name);now=time.time();key='registration|'+peer
    with connect(root) as db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone():raise AccessError('请先由管理员配置系统')
        rate=db.execute('SELECT * FROM failures WHERE key=?',(key,)).fetchone()
        if rate and rate['count']>=5 and now-rate['first_at']<900:raise AccessError('注册申请过于频繁，请15分钟后重试',429)
        db.execute('INSERT INTO failures VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=CASE WHEN ?-first_at>=900 THEN 1 ELSE count+1 END,first_at=CASE WHEN ?-first_at>=900 THEN ? ELSE first_at END',(key,now,now,now,now))
    encoded=password_hash(password);rid=uuid.uuid4().hex
    with connect(root) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM users WHERE username=?',(name,)).fetchone():raise ValueError('账号已存在，请使用其他账号')
        if db.execute("SELECT 1 FROM registrations WHERE username=? AND status='pending'",(name,)).fetchone():raise AccessError('该账号已有待审批申请，请勿重复提交',409)
        db.execute('INSERT INTO registrations VALUES (?,?,?,?,?,NULL,NULL,NULL)',(rid,name,encoded,'pending',now))
    return {'id':rid,'username':name,'status':'pending','message':'注册申请已提交，待管理员审批'}

def registrations(actor,root=None):
    require_admin(actor)
    with connect(root) as db:return [dict(row) for row in db.execute("SELECT id,username,status,created_at FROM registrations WHERE status='pending' ORDER BY created_at,id")]

def review_registration(actor,rid,decision,root=None):
    require_admin(actor)
    if decision not in ('approve','reject'):raise ValueError('请选择批准或拒绝')
    with connect(root) as db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT * FROM registrations WHERE id=?',(rid,)).fetchone()
        if not row:raise AccessError('注册申请不存在',404)
        if row['status']!='pending':raise AccessError('该申请已处理，请刷新列表',409)
        uid=None;status='rejected'
        if decision=='approve':
            if db.execute('SELECT 1 FROM users WHERE username=?',(row['username'],)).fetchone():raise AccessError('账号已存在，不能覆盖，请拒绝此申请',409)
            uid=uuid.uuid4().hex;status='approved'
            db.execute('INSERT INTO users VALUES (?,?,?,?,0,0,?)',(uid,row['username'],row['password'],'user',time.time()))
            db.execute('DELETE FROM failures WHERE substr(key,1,?)=?',(len(row['username'])+1,row['username']+'|'))
        db.execute('UPDATE registrations SET status=?,reviewed_at=?,reviewed_by=?,user_id=? WHERE id=?',(status,time.time(),actor['id'],uid,rid))
    return {'id':rid,'username':row['username'],'status':status}

def login(name,password,peer,root=None):
    name=username(name);key=name+'|'+peer;now=time.time()
    with connect(root) as db:
        failed=db.execute('SELECT * FROM failures WHERE key=?',(key,)).fetchone()
        if failed and failed['count']>=5 and now-failed['first_at']<900:raise AccessError('登录尝试过多，请15分钟后重试',429)
        row=db.execute('SELECT * FROM users WHERE username=?',(name,)).fetchone()
        registration=db.execute('SELECT password,status FROM registrations WHERE username=? ORDER BY created_at DESC,id DESC LIMIT 1',(name,)).fetchone() if not row else None
    valid=row and not row['disabled'] and password_ok(password,row['password'])
    if not valid:
        with connect(root) as db:
            db.execute('INSERT INTO failures VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=CASE WHEN ?-first_at>=900 THEN 1 ELSE count+1 END,first_at=CASE WHEN ?-first_at>=900 THEN ? ELSE first_at END',(key,now,now,now,now))
        if registration and password_ok(password,registration['password']):
            if registration['status']=='pending':raise AccessError('注册申请待管理员审批，暂不能登录',401)
            if registration['status']=='rejected':raise AccessError('注册申请未通过，请重新注册或联系管理员',401)
        raise AccessError('账号或密码错误',401)
    token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32)
    with connect(root) as db:
        db.execute('DELETE FROM failures WHERE key=?',(key,))
        db.execute('INSERT INTO sessions VALUES (?,?,?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),row['id'],csrf,now,now))
    return token,csrf,public_user(row)

def authenticate(cookie,root=None,*,touch=True):
    try:c=SimpleCookie();c.load(cookie or '');token=c[COOKIE].value
    except (KeyError,TypeError):return None
    key=hashlib.sha256(token.encode()).hexdigest();now=time.time()
    with connect(root) as db:
        row=db.execute('SELECT u.*,s.csrf,s.created_at AS session_created,s.last_seen FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?',(key,)).fetchone()
        if not row:return None
        if row['disabled'] or now-row['session_created']>28800 or now-row['last_seen']>1800:
            db.execute('DELETE FROM sessions WHERE token=?',(key,));return None
        if touch:db.execute('UPDATE sessions SET last_seen=? WHERE token=?',(now,key))
        return {**public_user(row),'csrf':row['csrf'],'session':key}

def logout(user,root=None):
    if user:
        with connect(root) as db:db.execute('DELETE FROM sessions WHERE token=?',(user['session'],))
def change_password(user,old,new,root=None):
    with connect(root) as db:row=db.execute('SELECT password FROM users WHERE id=?',(user['id'],)).fetchone()
    if not password_ok(old,row['password']):raise AccessError('当前密码错误')
    encoded=password_hash(new)
    with connect(root) as db:
        db.execute('UPDATE users SET password=?,must_change=0 WHERE id=?',(encoded,user['id']))
        db.execute('DELETE FROM sessions WHERE user_id=?',(user['id'],))

def users(user,root=None):
    require_admin(user)
    with connect(root) as db:return [public_user(x) for x in db.execute('SELECT * FROM users ORDER BY created_at')]
def create_user(actor,name,password,root=None):
    require_admin(actor);name=username(name);encoded=password_hash(password);uid=uuid.uuid4().hex
    with connect(root) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM registrations WHERE username=? AND status='pending'",(name,)).fetchone():raise AccessError('该账号有待审批注册，请先审批',409)
        try:db.execute('INSERT INTO users VALUES (?,?,?,?,0,1,?)',(uid,name,encoded,'user',time.time()))
        except sqlite3.IntegrityError:raise ValueError('账号已存在')
    return {'id':uid,'username':name,'role':'user'}
def update_user(actor,uid,disabled=None,password=None,root=None):
    require_admin(actor)
    with connect(root) as db:target=db.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
    if not target:raise AccessError('账号不存在',404)
    if target['role']=='admin':raise AccessError('管理员请使用修改密码功能；不能停用初始管理员')
    encoded=password_hash(password) if password is not None else None
    with connect(root) as db:
        if disabled is not None:
            if type(disabled) is not bool:raise ValueError('停用状态需为布尔值')
            db.execute('UPDATE users SET disabled=? WHERE id=?',(int(disabled),uid))
        if encoded:db.execute('UPDATE users SET password=?,must_change=1 WHERE id=?',(encoded,uid))
        db.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
    return {'updated':True}

def register_upload(aid,user,root=None):
    with connect(root) as db:db.execute('INSERT OR IGNORE INTO documents VALUES (?,?,0,?)',(aid,user['id'],time.time()))
def upload_ids(root=None):
    initialize(root)
    with connect(root) as db:return {x[0] for x in db.execute('SELECT id FROM documents')}
def is_upload(aid,root=None):return aid in upload_ids(root)
def authorize_doc(user,aid,write=False,root=None):
    if admin(user):return
    with connect(root) as db:row=db.execute('SELECT * FROM documents WHERE id=?',(aid,)).fetchone()
    if not row:raise AccessError('公告不存在或无权访问',404)
    if write and row['owner_id']!=user['id']:raise AccessError('仅上传人或管理员可更正、删除此公告')
def remember_job(jid,user,scope,root=None):
    with connect(root) as db:db.execute('INSERT OR IGNORE INTO jobs VALUES (?,?,?)',(jid,user['id'],scope))
def ownership_snapshot(root=None):
    """One request-local ownership read; never cache authorization across requests."""
    initialize(root)
    with connect(root) as db:
        return {'root':str(Path(root or common.ROOT).absolute()),'uploads':{row[0] for row in db.execute('SELECT id FROM documents')},'jobs':{row['id']:dict(row) for row in db.execute('SELECT * FROM jobs')},'runs':{row['id']:row['scope'] for row in db.execute('SELECT id,scope FROM runs')}}

def _ownership_root(ownership,root):
    if ownership['root']!=str(Path(root or common.ROOT).absolute()):raise ValueError('归属快照与工作目录不符')

def job_context(job,root=None,*,ownership=None):
    if ownership is not None:
        _ownership_root(ownership,root);row=ownership['jobs'].get(job['job_id'])
    else:
        with connect(root) as db:row=db.execute('SELECT * FROM jobs WHERE id=?',(job['job_id'],)).fetchone()
    if row:return dict(row)
    ids=ownership['uploads'] if ownership is not None else upload_ids(root);scope='uploads' if job.get('items') and all(i['announcement_id'] in ids for i in job['items']) else 'training'
    return {'id':job['job_id'],'owner_id':None,'scope':scope}
def authorize_job(user,job,write=False,root=None):
    ctx=job_context(job,root)
    if admin(user):return ctx
    if ctx['scope']!='uploads':raise AccessError('任务不存在或无权访问',404)
    if write and ctx['owner_id']!=user['id']:raise AccessError('仅任务发起人或管理员可续跑')
    return ctx
def register_run(rid,aid,jid=None,root=None):
    owner=None;scope='uploads' if is_upload(aid,root) else 'training'
    with connect(root) as db:
        if jid:
            row=db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone()
            if row:owner=row['owner_id'];scope=row['scope']
        db.execute('INSERT OR IGNORE INTO runs VALUES (?,?,?)',(rid,owner,scope))
def run_scope(row,root=None,*,ownership=None):
    if ownership is not None:
        _ownership_root(ownership,root);saved=ownership['runs'].get(row['run_id']);uploaded=row.get('announcement_id') in ownership['uploads']
    else:
        with connect(root) as db:entry=db.execute('SELECT scope FROM runs WHERE id=?',(row['run_id'],)).fetchone()
        saved=entry['scope'] if entry else None;uploaded=is_upload(row.get('announcement_id'),root) if saved is None else False
    return saved if saved is not None else ('uploads' if uploaded else 'training')
def authorize_run(user,row,root=None):
    if not admin(user) and run_scope(row,root)!='uploads':raise AccessError('运行不存在或无权访问',404)
def scope(user,value):
    if value not in ('uploads','training'):raise ValueError('无效数据范围')
    if value=='training':require_admin(user)
    return value

def authorize_file(user,relative,root=None):
    raw=re.split(r'[/\\]',relative)
    if any(p in ('','..','.') or p.endswith((' ','.')) or ':' in p or '\x00' in p for p in raw):raise AccessError('非法文件路径')
    root=Path(root or common.ROOT);parts=Path(relative).parts
    if not parts or not (root/relative).resolve().is_relative_to(root.resolve()):raise AccessError('禁止访问此文件')
    if admin(user):return
    if len(parts)>=3 and parts[0]=='runs' and parts[2] in ('run.json','parsed.json','result.json','export.json','result.xlsx'):
        p=root/'runs'/parts[1]/'run.json'
        if len(parts)!=3 or not p.is_file():raise AccessError('文件不存在或无权访问',404)
        authorize_run(user,common.read(p),root);return
    if len(parts)==3 and parts[0]=='jobs' and parts[2] in ('job.json','batch.json','export.json','result.xlsx'):
        p=root/'jobs'/parts[1]/'job.json'
        if p.is_file():authorize_job(user,common.read(p),root=root);return
    if len(parts)==4 and parts[:2]==('data','pages') and re.fullmatch(r'p-[1-9][0-9]*\.png',parts[3]):authorize_doc(user,parts[2],root=root);return
    if len(parts)==3 and parts[:2]==('data','pdfs'):
        from .catalog import catalog
        if any(d['announcement_id'] in upload_ids(root) and d['filename']==parts[2] for d in catalog(include_deleted=True)):return
    raise AccessError('文件不存在或无权访问',404)

@contextlib.contextmanager
def actor_context(user):
    token=ACTOR.set(user)
    try:yield
    finally:ACTOR.reset(token)
