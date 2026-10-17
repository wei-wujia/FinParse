"""Real registration HTTP checks; all accounts and receipts stay in the sandbox."""
import concurrent.futures,json,unittest
from pipeline import access_control as ac,operation_audit as audit
from tests.access_sandbox import Sandbox

class RegistrationHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.box=Sandbox();cls.s=cls.box.__enter__()
    @classmethod
    def tearDownClass(cls):cls.box.__exit__(None,None,None)
    def setUp(self):
        with ac.connect() as db:db.execute("DELETE FROM failures WHERE key LIKE 'registration|%'")
    def register(self,name,password='123456',**extra):
        c=self.s.client();r=c.post('/api/auth/register',json={'username':name,'password':password,**extra})
        self.assertEqual(202,r.status_code,r.text);self.assertNotIn('set-cookie',r.headers);return c,r.json()
    def review(self,rid,decision='approve'):
        return self.s.admin.post('/api/auth/registrations/review',json={'id':rid,'decision':decision})
    def test_01_pending_has_no_login_or_data_access(self):
        c,row=self.register('pending_signup',role='admin',disabled=False,must_change=False)
        self.assertEqual('pending',row['status']);self.assertEqual(401,c.get('/api/catalog').status_code)
        login=c.post('/api/auth/login',json={'username':'pending_signup','password':'123456'})
        self.assertEqual(401,login.status_code);self.assertIn('审批',login.json()['error'])
        self.assertIsNone(c.get('/api/auth/me').json()['user'])
        listed=self.s.admin.get('/api/auth/registrations').json()['registrations'];self.assertIn(row['id'],[x['id'] for x in listed])
        self.assertNotIn('password',json.dumps(listed));self.assertNotIn('123456',json.dumps(listed))
        with ac.connect() as db:
            stored=db.execute('SELECT password FROM registrations WHERE id=?',(row['id'],)).fetchone()[0]
            self.assertTrue(stored.startswith('scrypt$'));self.assertTrue(ac.password_ok('123456',stored))
            self.assertIsNone(db.execute('SELECT 1 FROM users WHERE username=?',('pending_signup',)).fetchone())
    def test_02_admin_approval_uses_registered_password_and_user_role(self):
        c,row=self.register('approved_signup',password='1',role='admin')
        with ac.connect() as db:db.execute('INSERT INTO failures VALUES (?,?,?)',('approvedXsignup|127.0.0.1',5,0))
        for _ in range(5):self.assertEqual(401,c.post('/api/auth/login',json={'username':'approved_signup','password':'1'}).status_code)
        result=self.review(row['id']);self.assertEqual(200,result.status_code,result.text)
        login=c.post('/api/auth/login',json={'username':'approved_signup','password':'1'});self.assertEqual(200,login.status_code,login.text)
        self.s.set_csrf(c,login);user=login.json()['user'];self.assertEqual('user',user['role']);self.assertFalse(user['must_change'])
        self.assertEqual(200,c.get('/api/catalog').status_code);self.assertEqual(403,c.get('/api/quality/summary?scope=training').status_code)
        self.assertEqual(409,self.review(row['id']).status_code)
        with ac.connect() as db:
            saved=db.execute('SELECT status,reviewed_by,user_id FROM registrations WHERE id=?',(row['id'],)).fetchone()
            self.assertEqual('approved',saved['status']);self.assertEqual(user['id'],saved['user_id']);self.assertTrue(saved['reviewed_by'])
            self.assertEqual(5,db.execute('SELECT count FROM failures WHERE key=?',('approvedXsignup|127.0.0.1',)).fetchone()[0])
    def test_03_rejected_cannot_login_but_may_reapply(self):
        c,row=self.register('rejected_signup');self.assertEqual(200,self.review(row['id'],'reject').status_code)
        login=c.post('/api/auth/login',json={'username':'rejected_signup','password':'123456'})
        self.assertEqual(401,login.status_code);self.assertIn('未通过',login.json()['error'])
        _,new=self.register('rejected_signup',password='new');self.assertNotEqual(row['id'],new['id'])
        self.assertEqual(409,self.review(row['id']).status_code)
    def test_04_review_is_admin_only_with_csrf(self):
        c,row=self.register('protected_signup')
        self.assertEqual(401,c.get('/api/auth/registrations').status_code)
        for url in ('/api/auth/registrations','/api/auth/users'):self.assertEqual(403,self.s.a.get(url).status_code)
        payload={'id':row['id'],'decision':'approve'}
        self.assertEqual(401,c.post('/api/auth/registrations/review',json=payload).status_code)
        self.assertEqual(403,self.s.a.post('/api/auth/registrations/review',json=payload).status_code)
        self.assertEqual(403,self.s.admin.post('/api/auth/registrations/review',json=payload,headers={'X-CSRF-Token':'wrong'}).status_code)
        self.assertEqual(400,self.review(row['id'],'elevate_to_admin').status_code)
    def test_05_duplicate_names_cannot_overwrite_passwords(self):
        _,row=self.register('unique_signup');other=self.s.client()
        r=other.post('/api/auth/register',json={'username':'UNIQUE_SIGNUP','password':'attacker'});self.assertEqual(409,r.status_code)
        r=self.s.admin.post('/api/auth/users/create',json={'username':'unique_signup','password':'attacker'});self.assertEqual(409,r.status_code)
        r=other.post('/api/auth/register',json={'username':'admin_fixture','password':'attacker'});self.assertEqual(400,r.status_code)
        self.assertEqual(200,self.review(row['id']).status_code)
        self.assertEqual(200,other.post('/api/auth/login',json={'username':'unique_signup','password':'123456'}).status_code)
    def test_06_validation_origin_and_rate_limit(self):
        c=self.s.client()
        self.assertEqual(400,c.post('/api/auth/register',json={'username':'a','password':'1'}).status_code)
        self.assertEqual(400,c.post('/api/auth/register',json={'username':'empty_password','password':''}).status_code)
        self.assertEqual(403,c.post('/api/auth/register',json={'username':'bad_origin','password':'1'},headers={'Origin':'https://attacker.invalid'}).status_code)
        self.assertEqual(403,c.post('/api/auth/register',json={'username':'bad_header','password':'1'},headers={'X-FinParse':''}).status_code)
        with ac.connect() as db:db.execute("DELETE FROM failures WHERE key LIKE 'registration|%'")
        for i in range(5):self.register('rate_signup_'+str(i))
        self.assertEqual(429,c.post('/api/auth/register',json={'username':'rate_signup_blocked','password':'1'}).status_code)
    def test_07_concurrent_review_creates_one_account(self):
        _,row=self.register('concurrent_signup');actor=self.s.admin.get('/api/auth/me').json()['user']
        def review():
            try:return ac.review_registration(actor,row['id'],'approve')['status']
            except ac.AccessError as e:return e.status
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:review(),range(2)))
        self.assertCountEqual(['approved',409],results)
        with ac.connect() as db:self.assertEqual(1,db.execute("SELECT count(*) FROM users WHERE username='concurrent_signup'").fetchone()[0])
    def test_08_audit_has_review_result_without_passwords(self):
        _,row=self.register('audited_signup');self.assertEqual(200,self.review(row['id']).status_code)
        data=self.s.admin.get('/api/audit/export').json()['rows']
        events=[r for r in data if r['action']=='registration_review' and r.get('subject',{}).get('id')==row['id']]
        self.assertTrue(events);self.assertTrue(all(r['actor_role']=='admin' for r in events));self.assertNotIn('password',json.dumps(events))
        public=self.s.a.get('/api/audit/export').json()['rows'];self.assertFalse(any(r['action'] in ('register','registration_review') for r in public))

if __name__=='__main__':unittest.main()
