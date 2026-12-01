import pytest
from app import create_app


@pytest.fixture
def client(tmp_path):
    return create_app({'TESTING': True, 'SECRET_KEY': 'x' * 40, 'DATA_DIR': tmp_path}).test_client()


def token(client):
    client.get('/')
    with client.session_transaction() as session:
        return session['csrf']


def test_private_routes(client):
    assert client.get('/attendance').status_code == 401
    assert client.get('/get_attendance').status_code == 401
    assert client.post('/save_image').status_code == 403


def test_registration_and_login(client):
    data = dict(name='Demo', enrollment='DEMO01', email='demo@example.invalid', branch='CSE', year='1', password='demo-password-123', consent='yes', csrf_token=token(client))
    assert client.post('/register', data=data).location.endswith('/capture')
    assert client.get('/get_attendance').json == []
    assert client.post('/logout', data={'csrf_token': token(client)}).status_code == 302
    assert client.get('/get_attendance').status_code == 401
    assert client.post('/verify_user', data={'csrf_token': token(client), 'enrollment': 'DEMO01', 'password': 'wrong'}).location.endswith('/')
    assert client.post('/verify_user', data={'csrf_token': token(client), 'enrollment': 'DEMO01', 'password': data['password']}).location.endswith('/capture')


def test_consent_and_csrf(client):
    assert client.post('/register', data={}).status_code == 403
    assert client.post('/register', data={'csrf_token': token(client)}).status_code == 302
    assert client.get('/get_attendance').status_code == 401
