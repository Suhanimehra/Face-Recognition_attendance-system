import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.database import User, AccountToken, AccountAudit, make_engine
from backend.main import create_app
from backend.security import password_hash, digest
from test_app import DATA, auth, bearer, csrf

@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv('REQUIRE_STUDENT_APPROVAL','1')
    monkeypatch.setenv('REQUIRE_EMAIL_VERIFICATION','1')
    monkeypatch.setenv('RESEND_API_KEY','fake')
    monkeypatch.setenv('EMAIL_FROM','demo@example.invalid')
    monkeypatch.setenv('PUBLIC_BASE_URL','http://127.0.0.1:5000')
    sent=[]
    monkeypatch.setattr('backend.accounts.AccountService.deliver',lambda self,email,purpose,token:sent.append((email,purpose,token)))
    url='sqlite:///'+str(tmp_path/'account.db')
    engine=make_engine(url)
    with TestClient(create_app(url,'x'*40,init_schema=True,secure=False)) as c:
        with Session(engine) as s:
            s.add(User(name='Admin',enrollment='ADMIN',email='admin@example.invalid',branch='ADMIN',year='0',password_hash=password_hash(DATA['password']),consent_at='demo',role='admin'));s.commit()
        yield c,engine,sent
    engine.dispose()


def admin_login(c):
    assert c.post('/verify_user',data={'csrf_token':csrf(c),'enrollment':'ADMIN','password':DATA['password']},follow_redirects=False).headers['location']=='/admin'


def test_approval_verification_and_revocation(setup):
    c,engine,sent=setup
    result=c.post('/api/v1/auth/register',json=DATA)
    assert result.status_code==201
    uid=result.json()['id']; assert not result.json()['approved'] and not result.json()['email_verified']
    token=sent[-1][2]
    assert c.get('/verify-email').status_code==200
    with Session(engine) as s:
        assert s.get(AccountToken,digest(token)) is not None
        assert s.get(AccountToken,token) is None
    assert c.post('/api/v1/auth/login',json={'enrollment':DATA['enrollment'],'password':DATA['password']}).status_code==403
    assert c.post('/verify-email',data={'csrf_token':csrf(c),'token':token},follow_redirects=False).status_code==303
    with Session(engine) as s:
        assert s.get(User,uid).email_verified and s.get(AccountToken,digest(token)) is None
    admin_login(c)
    assert DATA['email'] in c.get('/admin/students?q=Demo').text
    assert c.post(f'/admin/students/{uid}',data={'action':'approve','csrf_token':csrf(c)},follow_redirects=False).status_code==303
    tokens=auth(c); assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==200
    assert c.get(f'/admin/students/{uid}').status_code==200
    assert c.post(f'/admin/students/{uid}',data={'action':'deactivate','csrf_token':csrf(c)},follow_redirects=False).status_code==303
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==403
    assert c.post('/api/v1/auth/refresh',json={'refresh_token':tokens['refresh_token']}).status_code==401
    assert c.post(f'/admin/students/{uid}',data={'action':'activate','csrf_token':csrf(c)},follow_redirects=False).status_code==303
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==401
    with Session(engine) as s: assert len(s.scalars(select(AccountAudit).where(AccountAudit.user_id==uid)).all())>=4


def test_reset_password_single_use_and_browser_revocation(setup):
    c,engine,sent=setup
    admin_login(c)
    assert c.get('/forgot-password').status_code==200
    assert c.get('/reset-password').status_code==200
    old_cookie=c.cookies.get('session'); old_tokens=auth(c,'ADMIN')
    assert c.post('/forgot-password',data={'csrf_token':csrf(c),'email':'admin@example.invalid'},follow_redirects=False).status_code==303
    token=sent[-1][2]; new='new-password-4567'
    assert c.post('/reset-password',data={'csrf_token':csrf(c),'token':token,'password':new,'confirm':new},follow_redirects=False).status_code==303
    assert c.get('/api/v1/me',headers=bearer(old_tokens)).status_code==401
    c.cookies.clear()
    c.cookies.set('session',old_cookie,domain='testserver.local',path='/')
    assert c.get('/admin').status_code==401
    c.cookies.clear()
    assert c.post('/reset-password',data={'csrf_token':csrf(c),'token':token,'password':DATA['password'],'confirm':DATA['password']},follow_redirects=False).status_code==303
    assert c.post('/api/v1/auth/login',json={'enrollment':'ADMIN','password':new}).status_code==200
    assert c.post('/api/v1/auth/login',json={'enrollment':'ADMIN','password':DATA['password']}).status_code==401


def test_profile_and_student_admin_boundary(setup):
    c,engine,sent=setup
    admin_login(c)
    assert c.get('/profile').status_code==200
    assert c.post('/profile',data={'csrf_token':csrf(c),'name':'New Administrator'},follow_redirects=False).status_code==303
    assert 'New Administrator' in c.get('/profile').text
    assert c.post('/profile/password',data={'csrf_token':csrf(c),'current_password':DATA['password'],'password':'new-admin-password','confirm':'new-admin-password'},follow_redirects=False).status_code==303
    assert c.get('/admin').status_code==401


def test_expired_reset_and_role_boundary(setup):
    c,engine,sent=setup
    result=c.post('/api/v1/auth/register',json=DATA); uid=result.json()['id']
    token=sent[-1][2]
    c.post('/verify-email',data={'csrf_token':csrf(c),'token':token},follow_redirects=False)
    admin_login(c)
    c.post(f'/admin/students/{uid}',data={'action':'approve','csrf_token':csrf(c)},follow_redirects=False)
    student=auth(c)
    assert c.get('/admin/students',headers=bearer(student)).status_code==403
    assert c.post(f'/admin/students/{uid}',data={'action':'deactivate','csrf_token':csrf(c)},headers=bearer(student)).status_code==403
    c.post('/forgot-password',data={'csrf_token':csrf(c),'email':DATA['email']},follow_redirects=False)
    token=sent[-1][2]
    with Session(engine) as s:
        s.get(AccountToken,digest(token)).expires=0; s.commit()
    assert c.post('/reset-password',data={'csrf_token':csrf(c),'token':token,'password':'changed-password','confirm':'changed-password'},follow_redirects=False).status_code==303
    assert c.post('/api/v1/auth/login',json={'enrollment':DATA['enrollment'],'password':DATA['password']}).status_code==200
    assert c.post('/api/v1/auth/login',json={'enrollment':DATA['enrollment'],'password':'changed-password'}).status_code==401
