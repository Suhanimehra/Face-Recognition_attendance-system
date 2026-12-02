from alembic import command
from alembic.config import Config
from sqlalchemy import text
from backend.database import make_engine


def test_upgrade_preserves_legacy_attendance(tmp_path, monkeypatch):
    url='sqlite:///'+str(tmp_path/'migration.db')
    monkeypatch.setenv('DATABASE_URL',url)
    cfg=Config('alembic.ini')
    command.upgrade(cfg,'0001')
    engine=make_engine(url)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO accounts (id,name,enrollment,email,branch,year,consent_at,role,password_hash) VALUES (1,'Demo','D1','d@example.invalid','CSE','1','old','student','hash')"))
        conn.execute(text("INSERT INTO attendance_sessions (id,title,opened_at) VALUES (1,'Old','2026-01-01T00:00:00+00:00')"))
        conn.execute(text("INSERT INTO attendance_records (id,user_id,session_id,marked_at) VALUES (1,1,1,'2026-01-01T00:01:00+00:00')"))
    command.upgrade(cfg,'0002')
    with engine.begin() as conn:
        conn.execute(text("UPDATE accounts SET model=:model WHERE id=1"), {'model': b'SFACE1:encrypted-model'})
        conn.execute(text("INSERT INTO refresh_tokens (digest,user_id,expires) VALUES ('old',1,2000000000)"))
    command.upgrade(cfg,'0003')
    with engine.begin() as conn:
        conn.execute(text('UPDATE accounts SET approved=false,email_verified=false WHERE id=1'))
        conn.execute(text("INSERT INTO account_tokens (digest,user_id,purpose,expires) VALUES ('old',1,'verify',2000000000)"))
    command.upgrade(cfg,'0005')
    with engine.begin() as conn:
        conn.execute(text("UPDATE accounts SET recovery_digest='old-code' WHERE id=1"))
    command.upgrade(cfg,'head')
    with engine.connect() as conn:
        assert conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one()=='0007'
        from sqlalchemy import inspect
        assert any(i['name']=='ix_session_members_user_id' for i in inspect(conn).get_indexes('session_members'))
        assert 'recovery_digest' not in {column['name'] for column in inspect(conn).get_columns('accounts')}
        assert conn.execute(text('SELECT count(*) FROM attendance_records')).scalar_one()==1
        assert conn.execute(text('SELECT count(*) FROM accounts')).scalar_one()==1
        row=conn.execute(text('SELECT model, active, auth_version FROM accounts WHERE id=1')).one()
        assert tuple(row)==(b'SFACE1:encrypted-model',1,0)
        assert conn.execute(text('SELECT count(*) FROM refresh_tokens')).scalar_one()==0
        assert conn.execute(text('SELECT closed_at FROM attendance_sessions')).scalar_one()
        assert conn.execute(text('SELECT count(*) FROM session_members')).scalar_one()==0
    engine.dispose()
