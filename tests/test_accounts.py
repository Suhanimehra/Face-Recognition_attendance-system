import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.database import User, AccountAudit, make_engine
from backend.main import create_app
from backend.security import password_hash
from test_app import DATA, auth, bearer, csrf

@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv('REQUIRE_STUDENT_APPROVAL','1')
    monkeypatch.setenv('REQUIRE_EMAIL_VERIFICATION','1')
    url='sqlite:///'+str(tmp_path/'account.db')
    engine=make_engine(url)
    with TestClient(create_app(url,'x'*40,init_schema=True,secure=False)) as c:
        with Session(engine) as s:
            s.add(User(name='Admin',enrollment='ADMIN',email='admin@example.invalid',branch='ADMIN',year='0',password_hash=password_hash(DATA['password']),consent_at='demo',role='admin'));s.commit()
        yield c,engine
    engine.dispose()


def admin_login(c):
    assert c.post('/verify_user',data={'csrf_token':csrf(c),'enrollment':'ADMIN','password':DATA['password']},follow_redirects=False).headers['location']=='/admin'


def test_immediate_registration_and_revocation(setup):
    c,engine=setup
    result=c.post('/api/v1/auth/register',json=DATA)
    assert result.status_code==201
    uid=result.json()['id']
    assert 'approved' not in result.json() and 'email_verified' not in result.json()
    tokens=auth(c); assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==200
    for path in ('/verify-email','/reset-password','/resend-verification'):
        assert c.get(path).status_code==404
    admin_login(c)
    assert DATA['email'] in c.get('/admin/students?q=Demo').text
    assert c.get(f'/admin/students/{uid}').status_code==200
    assert c.post(f'/admin/students/{uid}',data={'action':'deactivate','csrf_token':csrf(c)},follow_redirects=False).status_code==303
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==403
    assert c.post('/api/v1/auth/refresh',json={'refresh_token':tokens['refresh_token']}).status_code==401
    assert c.post(f'/admin/students/{uid}',data={'action':'activate','csrf_token':csrf(c)},follow_redirects=False).status_code==303
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==401
    with Session(engine) as s: assert len(s.scalars(select(AccountAudit).where(AccountAudit.user_id==uid)).all())==2


def test_admin_resets_student_password(setup):
    c,engine=setup
    uid=c.post('/api/v1/auth/register',json=DATA).json()['id']
    tokens=auth(c)
    c.post('/verify_user',data={'csrf_token':csrf(c),'enrollment':DATA['enrollment'],'password':DATA['password']},follow_redirects=False)
    old_cookie=c.cookies.get('session')
    admin_login(c)
    path=f'/admin/students/{uid}'
    new='replacement-password-123'
    payload={'action':'reset_password','password':new,'confirm':new,'admin_password':DATA['password'],'csrf_token':csrf(c)}
    assert c.post(path,data={**payload,'csrf_token':'bad'}).status_code==403
    assert c.post(path,data={**payload,'admin_password':'incorrect-password'},follow_redirects=False).status_code==303
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==200
    assert c.post(path,data={**payload,'confirm':'mismatch'},follow_redirects=False).status_code==303
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==200
    assert c.post(path,data=payload,follow_redirects=False).status_code==303
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==401
    assert c.post('/api/v1/auth/refresh',json={'refresh_token':tokens['refresh_token']}).status_code==401
    c.cookies.clear(); c.cookies.set('session',old_cookie,domain='testserver.local',path='/')
    assert c.get('/attendance').status_code==401
    assert c.post('/api/v1/auth/login',json={'enrollment':DATA['enrollment'],'password':new}).status_code==200
    assert c.post('/api/v1/auth/login',json={'enrollment':DATA['enrollment'],'password':DATA['password']}).status_code==401
    with Session(engine) as s:
        assert s.scalar(select(AccountAudit).where(AccountAudit.user_id==uid)).action=='reset_password'


def test_profile_and_student_admin_boundary(setup):
    c,engine=setup
    admin_login(c)
    assert c.get('/profile').status_code==200
    assert c.post('/profile',data={'csrf_token':csrf(c),'name':'New Administrator'},follow_redirects=False).status_code==303
    assert 'New Administrator' in c.get('/profile').text
    assert c.post('/profile/password',data={'csrf_token':csrf(c),'current_password':DATA['password'],'password':'new-admin-password','confirm':'new-admin-password'},follow_redirects=False).status_code==303
    assert c.get('/admin').status_code==401


def test_role_boundary_and_immutable_identity(setup):
    c,engine=setup
    uid=c.post('/api/v1/auth/register',json=DATA).json()['id']
    student=auth(c)
    assert c.get('/admin/students',headers=bearer(student)).status_code==403
    assert c.post(f'/admin/students/{uid}',data={'action':'reset_password','csrf_token':csrf(c)},headers=bearer(student)).status_code==403
    admin_login(c)
    assert c.post(f'/admin/students/{uid}',data={'action':'edit','csrf_token':csrf(c),'name':'Updated','branch':'CSE','year':'2','email':'other@example.invalid','enrollment':'OTHER'},follow_redirects=False).status_code==303
    with Session(engine) as s:
        user=s.get(User,uid)
        assert (user.name,user.email,user.enrollment)==('Updated',DATA['email'],DATA['enrollment'])


def test_operator_admin_recovery(setup):
    from backend.reset_admin_password import reset_admin
    c,engine=setup
    old=auth(c,'ADMIN')
    new='replacement-admin-123'
    with Session(engine) as s:
        reset_admin(s,'ADMIN',new)
    assert c.get('/api/v1/me',headers=bearer(old)).status_code==401
    assert c.post('/api/v1/auth/login',json={'enrollment':'ADMIN','password':new}).status_code==200


def test_self_service_recovery(setup):
    import re
    c, engine = setup
    uid = c.post('/api/v1/auth/register', json=DATA).json()['id']
    tokens = auth(c)
    c.post('/verify_user', data={'csrf_token':csrf(c),'enrollment':DATA['enrollment'],'password':DATA['password']})
    token = csrf(c)
    assert c.post('/profile/recovery-code', data={'csrf_token':token,'current_password':'wrong-password'}, follow_redirects=False).status_code == 303
    response = c.post('/profile/recovery-code', data={'csrf_token':token,'current_password':DATA['password']})
    code = re.search(r'id="recovery-code">([^<]+)', response.text).group(1)
    from backend.security import digest
    with Session(engine) as s:
        assert s.get(User,uid).recovery_digest == digest(code)
    c.post('/logout', data={'csrf_token':csrf(c)})
    assert c.get('/forgot-password').status_code == 200
    payload = {'csrf_token':csrf(c),'enrollment':DATA['enrollment'],'recovery_code':code,'password':'replacement-password-123','confirm':'replacement-password-123'}
    assert c.post('/forgot-password',data={**payload,'csrf_token':'bad'}).status_code == 403
    assert c.post('/forgot-password',data={**payload,'recovery_code':'x'*32},follow_redirects=False).headers['location'] == '/forgot-password'
    assert c.post('/forgot-password',data=payload,follow_redirects=False).headers['location'] == '/login'
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code == 401
    assert c.post('/api/v1/auth/refresh',json={'refresh_token':tokens['refresh_token']}).status_code == 401
    assert c.post('/api/v1/auth/login',json={'enrollment':DATA['enrollment'],'password':payload['password']}).status_code == 200
    with Session(engine) as s:
        assert s.get(User,uid).recovery_digest is None
    # Use a fresh CSRF token and verify that the consumed code cannot reset again.
    payload['csrf_token'] = csrf(c)
    assert c.post('/forgot-password',data=payload,follow_redirects=False).headers['location'] == '/forgot-password'
