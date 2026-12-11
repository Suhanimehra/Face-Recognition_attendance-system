import re
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from backend.main import create_app
from backend.database import make_engine, User
from backend.security import password_hash

DATA=dict(name='Demo',enrollment='DEMO01',email='demo@example.invalid',branch='CSE',year='1',password='demo-password-123',consent=True)

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('REQUIRE_EMAIL_VERIFICATION','0')
    monkeypatch.setenv('REQUIRE_STUDENT_APPROVAL','0')
    url='sqlite:///'+str(tmp_path/'test.db')
    with TestClient(create_app(url,'x'*40,init_schema=True,secure=False)) as c:
        with Session(make_engine(url)) as s:
            s.add(User(name='Admin',enrollment='ADMIN',email='admin@example.invalid',branch='ADMIN',year='0',password_hash=password_hash(DATA['password']),consent_at='demo',role='admin'));s.commit()
        yield c

def auth(c,enrollment='DEMO01'):
    return c.post('/api/v1/auth/login',json={'enrollment':enrollment,'password':DATA['password']}).json()

def bearer(tokens): return {'Authorization':'Bearer '+tokens['access_token']}
def csrf(c): return re.search(r'name="csrf_token" value="([^"]+)"',c.get('/').text).group(1)

def test_private_routes(client):
    assert client.get('/attendance').status_code==401
    assert client.get('/get_attendance').status_code==401
    assert client.post('/save_image',data={'a':'b'}).status_code==403

def test_registration_and_login(client):
    data={**DATA,'consent':'yes','csrf_token':csrf(client)}
    assert client.post('/register',data=data,follow_redirects=False).headers['location']=='/capture'
    assert client.get('/get_attendance').json()==[]
    assert client.post('/logout',data={'csrf_token':csrf(client)},follow_redirects=False).status_code==303
    assert client.get('/get_attendance').status_code==401
    assert client.post('/verify_user',data={'csrf_token':csrf(client),'enrollment':'DEMO01','password':DATA['password']},follow_redirects=False).headers['location']=='/capture'

def test_consent_and_csrf(client):
    assert client.post('/register',data={'x':'y'}).status_code==403
    assert client.post('/api/v1/auth/register',json={**DATA,'consent':False}).status_code==400

def test_token_rotation_and_roles(client):
    assert client.post('/api/v1/auth/register',json=DATA).status_code==201
    assert client.post('/api/v1/auth/register',json=DATA).status_code==409
    tokens=auth(client)
    assert client.get('/api/v1/me',headers=bearer(tokens)).json()['role']=='student'
    assert client.get('/api/v1/admin/students',headers=bearer(tokens)).status_code==403
    payload={'refresh_token':tokens['refresh_token']}
    assert client.post('/api/v1/auth/refresh',json=payload).status_code==200
    assert client.post('/api/v1/auth/refresh',json=payload).status_code==401

def test_admin_sessions(client):
    headers=bearer(auth(client,'ADMIN'))
    result=client.post('/api/v1/admin/sessions',json={'title':'Demo'},headers=headers)
    assert result.status_code==201
    sid=result.json()['id']
    assert client.get(f'/api/v1/admin/sessions/{sid}/attendance',headers=headers).json()==[]
    assert client.post(f'/api/v1/admin/sessions/{sid}/close',json={},headers=headers).json()['closed_at']

def test_enrollment_and_session_attendance(client, monkeypatch):
    monkeypatch.setattr('backend.main.enroll',lambda images:b'SFACE1:mock-model')
    monkeypatch.setattr('backend.main.verify',lambda image,model: model==b'SFACE1:mock-model')
    assert client.post('/register',data={**DATA,'consent':'yes','csrf_token':csrf(client)},follow_redirects=False).status_code==303
    token=csrf(client)
    files=[('images',('face.jpg',b'image'+bytes([i]),'image/jpeg')) for i in range(3)]
    assert client.post('/save_image',files=files,headers={'X-CSRF-Token':token}).status_code==200
    assert client.get('/attendance').status_code==200
    assert client.get('/admin').status_code==403
    def mark(): return client.post('/mark_attendance',files={'image':('face.jpg',b'face','image/jpeg')},headers={'X-CSRF-Token':token})
    assert mark().status_code==409
    admin=bearer(auth(client,'ADMIN'))
    sid=client.post('/api/v1/admin/sessions',headers=admin,json={'title':'Class A'}).json()['id']
    assert mark().json()['created'] is True
    assert mark().json()['created'] is False
    assert len(client.get('/get_attendance').json())==1
    assert len(client.get(f'/api/v1/admin/sessions/{sid}/attendance',headers=admin).json())==1
    client.post(f'/api/v1/admin/sessions/{sid}/close',headers=admin,json={})
    assert mark().status_code==409
    assert 'Delete facial model' not in client.get('/attendance').text
    assert client.post('/delete_enrollment',data={'csrf_token':token},follow_redirects=False).status_code==404
    assert client.get('/api/v1/me',headers=bearer(auth(client))).json()['enrolled'] is True
    assert mark().status_code==409

def test_admin_browser(client):
    assert client.post('/verify_user',data={'csrf_token':csrf(client),'enrollment':'ADMIN','password':DATA['password']},follow_redirects=False).headers['location']=='/admin'
    assert client.get('/admin').status_code==200
    assert client.post('/admin/sessions',data={'title':'Class','csrf_token':csrf(client)},follow_redirects=False).status_code==303


def test_legacy_enrollment_can_be_replaced(client, monkeypatch):
    assert client.post('/register',data={**DATA,'consent':'yes','csrf_token':csrf(client)},follow_redirects=False).status_code==303
    # Use the API's own enrollment endpoint to store a simulated old model.
    monkeypatch.setattr('backend.main.enroll',lambda images:b'legacy-model')
    token=csrf(client)
    def upload():
        files=[('images',('face.jpg',b'image'+bytes([i]),'image/jpeg')) for i in range(3)]
        return client.post('/save_image',files=files,headers={'X-CSRF-Token':token})
    assert upload().status_code==200
    assert client.get('/attendance',follow_redirects=False).headers['location']=='/capture'
    assert client.get('/api/v1/me',headers=bearer(auth(client))).json()['enrolled'] is False
    monkeypatch.setattr('backend.main.enroll',lambda images:b'SFACE1:new-model')
    assert upload().status_code==200
    assert upload().status_code==409
    assert client.get('/attendance').status_code==200


def test_react_bearer_workflow(client, monkeypatch):
    monkeypatch.setattr('backend.main.enroll', lambda images: b'SFACE1:react-model')
    monkeypatch.setattr('backend.main.verify', lambda image, model: model == b'SFACE1:react-model')
    assert client.post('/api/v1/auth/register', json=DATA).status_code == 201
    student = bearer(auth(client))
    admin = bearer(auth(client, 'ADMIN'))
    assert client.get('/api/v1/student/overview').status_code == 401
    assert client.get('/api/v1/student/overview', headers=admin).status_code == 403
    assert client.get('/api/v1/admin/sessions', headers=student).status_code == 403
    files = [('images', ('face.jpg', b'img'+bytes([i]), 'image/jpeg')) for i in range(3)]
    assert client.post('/api/v1/student/enrollment', files=files, headers=student).status_code == 200
    sid = client.post('/api/v1/admin/sessions', json={'title':'React'}, headers=admin).json()['id']
    assert client.get('/api/v1/admin/sessions', headers=admin).json()[0]['id'] == sid
    assert client.get('/api/v1/student/overview', headers=student).json()['active']['id'] == sid
    def mark():
        return client.post('/api/v1/student/attendance', files={'image':('face.jpg',b'face','image/jpeg')}, headers=student)
    assert client.post('/api/v1/student/attendance', files={'image':('face.jpg',b'face','image/jpeg')}, data={'session_id':str(sid+1)}, headers=student).status_code == 409
    assert mark().json()['created'] is True
    assert mark().json()['created'] is False
    assert client.get('/api/v1/student/overview', headers=student).json()['records'][0]['title'] == 'React'
    assert client.delete('/api/v1/student/enrollment', headers=student).status_code == 405
    assert client.get('/api/v1/me',headers=student).json()['enrolled'] is True
    assert mark().json()['created'] is False


def test_server_rendered_workspace(client):
    assert 'Attendance, made simpler.' in client.get('/').text
    assert 'Enrollment number' in client.get('/login').text
    assert 'Create your account' in client.get('/register').text
    assert client.get('/admin/sessions/1/records').status_code == 401
    client.post('/verify_user', data={'csrf_token':csrf(client),'enrollment':'ADMIN','password':DATA['password']})
    assert 'Attendance overview' in client.get('/admin').text
    assert client.get('/admin/sessions/999/records').status_code == 404
    client.post('/admin/sessions',data={'csrf_token':csrf(client),'title':'Physics demo'})
    response=client.get('/admin/sessions/1/records')
    assert response.status_code == 200 and 'Physics demo' in response.text
    client.post('/logout',data={'csrf_token':csrf(client)})
    client.post('/register',data={**DATA,'consent':'yes','csrf_token':csrf(client)})
    assert client.get('/admin/sessions/1/records').status_code == 403


def test_rate_limit_and_headers(client):
    for _ in range(10):
        assert client.post('/api/v1/auth/login',json={'enrollment':'UNKNOWN','password':DATA['password']}).status_code == 401
    assert client.post('/api/v1/auth/login',json={'enrollment':'UNKNOWN','password':DATA['password']}).status_code == 429
    assert 'camera=(self)' in client.get('/').headers['Permissions-Policy']


def test_export_and_readiness(client, monkeypatch):
    assert client.get('/admin/sessions/1/export.csv').status_code == 401
    client.post('/verify_user',data={'csrf_token':csrf(client),'enrollment':'ADMIN','password':DATA['password']})
    client.post('/admin/sessions',data={'csrf_token':csrf(client),'title':'Export demo'})
    result=client.get('/admin/sessions/1/export.csv')
    assert result.status_code == 200 and 'Student,Enrollment,Marked at (UTC)' in result.text
    monkeypatch.setattr('backend.main.check_ready',lambda: None)
    assert client.get('/ready').json() == {'status':'ready'}


def test_scoped_roster_and_corrections(client, monkeypatch):
    monkeypatch.setattr('backend.main.enroll',lambda images:b'SFACE1:mock')
    monkeypatch.setattr('backend.main.verify',lambda image,model:True)
    first=client.post('/api/v1/auth/register',json=DATA).json()['id']
    second=client.post('/api/v1/auth/register',json={**DATA,'name':'Other','enrollment':'OTHER','email':'other@example.invalid'}).json()['id']
    client.post('/verify_user',data={'csrf_token':csrf(client),'enrollment':'ADMIN','password':DATA['password']})
    token=csrf(client)
    def post(path,**fields): return client.post(path,data={'csrf_token':token,**fields},follow_redirects=False)
    assert post('/admin/classes',name='Batch A').status_code==303
    assert post('/admin/classes/1/subjects',name='Python').status_code==303
    assert post('/admin/classes/1/members',user_id=first,action='add').status_code==303
    assert client.get('/admin/classes').status_code==200
    assert post('/admin/sessions',title='Python 1',subject_id=1,duration=60,late_minutes=10).status_code==303
    assert post('/admin/sessions',title='Python 2',subject_id=1,duration=60,late_minutes=10).status_code==303
    assert post('/admin/classes/1/members',user_id=first,action='remove').status_code==303
    assert post('/admin/classes/1/members',user_id=second,action='add').status_code==303
    admin=bearer(auth(client,'ADMIN'))
    student=bearer(auth(client)); other=bearer(auth(client,'OTHER'))
    assert len(client.get('/api/v1/student/overview',headers=student).json()['available'])==2
    assert client.get('/api/v1/student/overview',headers=other).json()['available']==[]
    for headers in (student,other):
        files=[('images',('face.jpg',b'x'+bytes([i]),'image/jpeg')) for i in range(3)]
        assert client.post('/api/v1/student/enrollment',files=files,headers=headers).status_code==200
    def mark(headers,sid=None):
        return client.post('/api/v1/student/attendance',files={'image':('face.jpg',b'face','image/jpeg')},data={'session_id':sid} if sid else {},headers=headers)
    assert mark(student).status_code==409
    assert mark(other,1).status_code==409
    assert mark(student,1).json()['created'] is True
    assert mark(student,1).json()['created'] is False
    assert client.get('/api/v1/admin/sessions/1/attendance',headers=admin).json()[0]['status']=='present'
    assert post('/admin/sessions/2/close').status_code==303
    assert client.get('/api/v1/admin/sessions/2/attendance',headers=admin).json()[0]['status']=='absent'
    assert post(f'/admin/sessions/2/records/{first}',status='excused',reason='Medical leave').status_code==303
    assert 'Medical leave' in client.get('/admin/sessions/2/records').text
    assert client.get('/api/v1/admin/sessions/2/attendance',headers=admin).json()[0]['status']=='excused'
    assert 'excused' in client.get('/admin/sessions/2/export.csv').text
    assert any(r['status']=='excused' for r in client.get('/api/v1/student/overview',headers=student).json()['records'])
    assert client.post(f'/admin/sessions/2/records/{second}',data={'csrf_token':token,'status':'present','reason':'test'},headers=student).status_code==403


def test_expired_session_and_late_status(client, monkeypatch):
    from backend.main import now
    from datetime import datetime,timezone,timedelta
    monkeypatch.setattr('backend.main.enroll',lambda images:b'SFACE1:mock')
    monkeypatch.setattr('backend.main.verify',lambda image,model:True)
    client.post('/api/v1/auth/register',json=DATA)
    student=bearer(auth(client));admin=bearer(auth(client,'ADMIN'))
    files=[('images',('face.jpg',b'x'+bytes([i]),'image/jpeg')) for i in range(3)]
    client.post('/api/v1/student/enrollment',files=files,headers=student)
    sid=client.post('/api/v1/admin/sessions',json={'title':'Timed','duration':20,'late_minutes':5},headers=admin).json()['id']
    future=datetime.now(timezone.utc)+timedelta(minutes=10)
    monkeypatch.setattr('backend.main.now',lambda:future.isoformat())
    def mark(): return client.post('/api/v1/student/attendance',files={'image':('face.jpg',b'face','image/jpeg')},data={'session_id':sid},headers=student)
    assert mark().status_code==200
    assert client.get(f'/api/v1/admin/sessions/{sid}/attendance',headers=admin).json()[0]['status']=='late'
    monkeypatch.setattr('backend.main.now',lambda:(future+timedelta(minutes=20)).isoformat())
    assert mark().status_code==409
    assert client.get('/api/v1/student/overview',headers=student).json()['available']==[]


def test_class_subject_management(client):
    uid=client.post('/api/v1/auth/register',json=DATA).json()['id']
    client.post('/verify_user',data={'csrf_token':csrf(client),'enrollment':'ADMIN','password':DATA['password']})
    token=csrf(client)
    def post(path,**fields): return client.post(path,data={'csrf_token':token,**fields},follow_redirects=False)
    def message(path, expected, **fields):
        response=post(path,**fields)
        assert response.status_code==303
        assert expected in client.get(response.headers['location']).text
    assert post('/admin/classes',name='Batch A').status_code==303
    message('/admin/classes','A class with this name already exists.',name='Batch A')
    assert post('/admin/classes/1/subjects',name='Python').status_code==303
    message('/admin/classes/1/subjects','A subject with this name already exists',name='Python')
    message('/admin/classes/1/edit','Class updated.',name='CSE A')
    message('/admin/classes/1/subjects/1/edit','Subject updated.',name='ML')
    assert 'ML (CSE A)' in client.get('/admin').text
    assert post('/admin/classes/1/members',user_id=uid,action='add').status_code==303
    assert post('/admin/sessions',title='Lecture',subject_id=1).status_code==303
    message('/admin/classes/1/subjects/1/delete','Cannot delete this subject')
    message('/admin/classes/1/delete','Cannot delete this class')
    assert client.get('/admin/sessions/1/records').status_code==200
    assert post('/admin/classes',name='Unused').status_code==303
    assert post('/admin/classes/2/subjects',name='Unused subject').status_code==303
    assert post('/admin/classes/2/members',user_id=uid,action='add').status_code==303
    message('/admin/classes/2/subjects/2/delete','Subject deleted.')
    assert post('/admin/classes/2/subjects',name='Another subject').status_code==303
    message('/admin/classes/2/delete','Class deleted.')
    assert 'Unused' not in client.get('/admin/classes').text
    assert client.get('/api/v1/me',headers=bearer(auth(client))).status_code==200
    assert client.post('/admin/classes/1/delete',data={'csrf_token':token},headers=bearer(auth(client))).status_code==403
    assert client.post('/admin/classes/1/delete',data={}).status_code==403


def test_individual_sample_validation(client, monkeypatch):
    from vision import VisionError, VisionBusy
    def sample(data):
        if data == b'blur': raise VisionError('Image is blurry')
        if data == b'busy': raise VisionBusy('Camera service busy')
    monkeypatch.setattr('backend.main.embedding', sample)
    assert client.post('/capture/sample', files={'image': ('face.jpg', b'good')}).status_code == 403
    assert client.post('/register', data={**DATA, 'consent':'yes', 'csrf_token':csrf(client)}, follow_redirects=False).status_code == 303
    token = csrf(client)
    def validate(data):
        return client.post('/capture/sample', files={'image':('face.jpg',data)}, headers={'X-CSRF-Token':token})
    assert validate(b'good').json() == {'ok':True}
    assert validate(b'blur').status_code == 400
    assert validate(b'busy').status_code == 503
    assert client.get('/capture', follow_redirects=False).status_code == 200

def test_p8_reports_and_live_sessions(client):
    assert client.post('/api/v1/auth/register',json=DATA).status_code==201
    student_token=bearer(auth(client))
    admin_token=bearer(auth(client,'ADMIN'))
    assert client.get('/admin/reports',headers=student_token).status_code==403
    assert client.get('/attendance/live',headers=admin_token).status_code==403
    assert client.get('/attendance/live',headers=student_token).json()=={'sessions':[]}
    sid=client.post('/api/v1/admin/sessions',json={'title':'Analytics demo'},headers=admin_token).json()['id']
    assert client.get('/attendance/live',headers=student_token).json()['sessions'][0]['id']==sid
    assert client.get('/admin/sessions',headers=admin_token).status_code==200
    assert client.post(f'/api/v1/admin/sessions/{sid}/close',json={},headers=admin_token).status_code==200
    assert client.get('/attendance/live',headers=student_token).json()=={'sessions':[]}
    assert 'Absent' in client.get('/attendance/history',headers=student_token).text
    assert '0.0%' in client.get('/admin/reports',headers=admin_token).text

def test_p8_percentage():
    from backend.analytics import summarize, local_time
    rows=[{'final':True,'status':s} for s in ['present','late','absent','excused']]+[{'final':False,'status':'present'}]
    assert summarize(rows)['percentage']==66.7
    assert summarize([])['percentage'] is None
    assert local_time('2026-12-02T00:00:00+00:00')=='02 Dec 2026, 05:30 IST'


def test_browser_session_redirect_and_security_policy(client):
    result = client.get('/admin', headers={'Accept':'text/html'}, follow_redirects=False)
    assert result.status_code == 303 and result.headers['location'] == '/login'
    assert client.get('/admin').status_code == 401
    response = client.get('/')
    assert "object-src 'none'" in response.headers['content-security-policy']
    assert '/static/workspace.js' in response.text
    assert client.get('/docs').status_code == 200


def test_registration_feedback_preserves_nonsecret_fields(client):
    data={**DATA,'consent':'yes','csrf_token':csrf(client),'password':'short'}
    result=client.post('/register',data=data)
    assert result.status_code==400
    assert 'Password must contain 8' in result.text
    assert 'value="DEMO01"' in result.text
    assert 'value="short"' not in result.text
    assert client.post('/api/v1/auth/register',json=DATA).status_code==201
    result=client.post('/register',data={**data,'password':DATA['password']})
    assert result.status_code==409
    assert 'An account with these details already exists' in result.text
    assert 'value="demo@example.invalid"' in result.text
    assert DATA['password'] not in result.text
