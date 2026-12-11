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


def test_public_recovery_removed(setup):
    c, engine = setup
    assert 'Forgot password?' not in c.get('/login').text
    assert c.get('/forgot-password').status_code == 404
    assert c.post('/forgot-password', data={'enrollment': DATA['enrollment']}).status_code == 404
    c.post('/api/v1/auth/register', json=DATA)
    c.post('/verify_user', data={'csrf_token':csrf(c),'enrollment':DATA['enrollment'],'password':DATA['password']})
    assert 'Generate recovery code' not in c.get('/profile').text
    assert c.post('/profile/recovery-code', data={'csrf_token':csrf(c)}).status_code == 404


def test_admin_clear_and_delete_student(setup):
    from backend.database import Attendance, AttendanceSession, SessionMember, ClassGroup, ClassMember, AttendanceAudit, RefreshToken
    c, engine = setup
    uid = c.post('/api/v1/auth/register', json=DATA).json()['id']
    tokens = auth(c)
    other = c.post('/api/v1/auth/register', json={**DATA, 'enrollment':'OTHER', 'email':'other@example.invalid'}).json()['id']
    with Session(engine) as db:
        group = ClassGroup(name='Batch'); db.add(group); db.flush()
        row = AttendanceSession(title='Lecture', opened_at='2026-01-01T00:00:00+00:00', closed_at='2026-01-01T01:00:00+00:00', roster_locked=True)
        db.add(row); db.flush(); sid = row.id
        admin_id = db.scalar(select(User.id).where(User.role=='admin'))
        db.add_all([ClassMember(class_id=group.id,user_id=uid), SessionMember(session_id=sid,user_id=uid,status='present'), SessionMember(session_id=sid,user_id=other), Attendance(session_id=sid,user_id=uid,marked_at=row.opened_at), Attendance(session_id=sid,user_id=other,marked_at=row.opened_at), AttendanceAudit(session_id=sid,user_id=uid,admin_id=admin_id,previous='absent',status='present',reason='test',changed_at=row.opened_at)])
        db.commit()
    admin_login(c)
    path=f'/admin/students/{uid}'
    assert 'Delete / clear' not in c.get('/admin/students').text
    assert 'Manage' in c.get('/admin/students').text
    assert 'Clear attendance marks' in c.get(path).text
    def post(action, word, **extra):
        return c.post(path,data={'action':action,'confirmation':word,'admin_password':DATA['password'],'csrf_token':csrf(c),**extra},follow_redirects=False)
    assert post('delete_student','DELETE',csrf_token='wrong').status_code==403
    assert c.post(path,data={'action':'delete_student','csrf_token':csrf(c)},headers=bearer(tokens)).status_code==403
    assert post('delete_student','DELETE',admin_password='wrong').headers['location']==path
    assert post('delete_student','wrong').headers['location']==path
    assert post('clear_attendance','CLEAR',session_id=str(sid)).status_code==303
    with Session(engine) as db:
        assert db.get(User,uid) is not None
        assert db.get(SessionMember,(sid,uid)).status is None
        assert db.scalar(select(Attendance).where(Attendance.user_id==uid)) is None
        assert db.scalar(select(AttendanceAudit).where(AttendanceAudit.user_id==uid)) is not None
        assert db.scalar(select(Attendance).where(Attendance.user_id==other)) is not None
    assert post('delete_student','DELETE').headers['location']=='/admin/students'
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==401
    with Session(engine) as db:
        assert db.get(User,uid) is None
        assert db.get(User,other) is not None
        for table in (Attendance, SessionMember, ClassMember, AttendanceAudit, AccountAudit, RefreshToken):
            assert db.scalar(select(table).where(table.user_id==uid)) is None
        assert db.get(AttendanceSession,sid) is not None
    assert c.post('/api/v1/auth/register',json=DATA).status_code==201
    assert c.get('/api/v1/me',headers=bearer(tokens)).status_code==401


def test_eight_character_password_lifecycle(setup):
    c, engine = setup
    assert c.post('/api/v1/auth/register', json={**DATA, 'password':'seven77'}).status_code == 422
    short = 'Eight123'
    uid = c.post('/api/v1/auth/register', json={**DATA, 'password':short}).json()['id']
    assert c.post('/api/v1/auth/login', json={'enrollment':DATA['enrollment'],'password':short}).status_code == 200
    assert c.post('/verify_user',data={'csrf_token':csrf(c),'enrollment':DATA['enrollment'],'password':short},follow_redirects=False).headers['location']=='/capture'
    assert c.post('/profile/password',data={'csrf_token':csrf(c),'current_password':short,'password':'Newpass8','confirm':'Newpass8'},follow_redirects=False).headers['location']=='/login'
    assert c.post('/api/v1/auth/login', json={'enrollment':DATA['enrollment'],'password':'Newpass8'}).status_code == 200
    admin_login(c)
    assert c.post(f'/admin/students/{uid}',data={'csrf_token':csrf(c),'action':'reset_password','admin_password':DATA['password'],'password':'Reset888','confirm':'Reset888'},follow_redirects=False).status_code==303
    assert c.post('/api/v1/auth/login',json={'enrollment':DATA['enrollment'],'password':'Reset888'}).status_code==200


def test_selected_class_and_confirmed_history_deletion(setup):
    from backend.database import Attendance, AttendanceSession, SessionMember, ClassGroup, ClassMember, Subject, AttendanceAudit
    c, engine = setup
    uid = c.post('/api/v1/auth/register', json=DATA).json()['id']
    with Session(engine) as db:
        admin_id = db.scalar(select(User.id).where(User.role=='admin'))
        groups = [ClassGroup(name='Alpha'), ClassGroup(name='Beta')]
        db.add_all(groups); db.flush()
        subjects = [Subject(class_id=g.id,name='Subject '+g.name) for g in groups]
        db.add_all(subjects); db.flush()
        rows = [AttendanceSession(title='Lecture '+g.name,subject_id=s.id,opened_at='2026-01-01T00:00:00+00:00',closed_at='2026-01-01T01:00:00+00:00',roster_locked=True) for g,s in zip(groups,subjects)]
        db.add_all(rows); db.flush()
        for g,r in zip(groups,rows):
            db.add_all([ClassMember(class_id=g.id,user_id=uid),SessionMember(session_id=r.id,user_id=uid),Attendance(session_id=r.id,user_id=uid,marked_at=r.opened_at),AttendanceAudit(session_id=r.id,user_id=uid,admin_id=admin_id,previous='absent',status='present',reason='test',changed_at=r.opened_at)])
        ids=[g.id for g in groups]; sids=[r.id for r in rows]; subject_ids=[s.id for s in subjects]; db.commit()
    admin_login(c)
    page=c.get(f'/admin/classes?class_id={ids[1]}').text
    assert 'Subject Beta' in page and 'Subject Alpha' not in page
    assert 'name="class_id"' in page and 'attendance history' in page
    path=f'/admin/classes/{ids[0]}/delete'
    def remove(**fields): return c.post(path,data={'csrf_token':csrf(c),**fields},follow_redirects=False)
    assert 'Cannot delete this class' in c.get(remove().headers['location']).text
    assert 'Incorrect administrator password' in c.get(remove(confirmation='DELETE',admin_password='wrong').headers['location']).text
    assert remove(confirmation='DELETE',admin_password=DATA['password']).headers['location']=='/admin/classes'
    with Session(engine) as db:
        assert db.get(ClassGroup,ids[0]) is None and db.get(ClassGroup,ids[1]) is not None
        assert db.get(User,uid) is not None
        assert db.get(Subject,subject_ids[0]) is None and db.get(Subject,subject_ids[1]) is not None
        assert db.get(AttendanceSession,sids[0]) is None and db.get(AttendanceSession,sids[1]) is not None
        for table in (Attendance,AttendanceAudit,SessionMember):
            assert db.scalar(select(table).where(table.session_id==sids[0])) is None
            assert db.scalar(select(table).where(table.session_id==sids[1])) is not None
        assert db.get(ClassMember,(ids[0],uid)) is None and db.get(ClassMember,(ids[1],uid)) is not None
