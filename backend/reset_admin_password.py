"""Offline administrator recovery for trusted operators with database access."""
import os
from getpass import getpass
from sqlalchemy import select
from sqlalchemy.orm import Session
from .database import make_engine, User
from .security import password_hash
from .accounts import revoke, audit


def reset_admin(session, enrollment, password):
    if not 12 <= len(password) <= 128:
        raise ValueError('Password must contain 12–128 characters.')
    admin = session.scalar(select(User).where(User.enrollment == enrollment.strip().upper(), User.role == 'admin').with_for_update())
    if not admin:
        raise ValueError('Administrator not found.')
    admin.password_hash = password_hash(password)
    revoke(session, admin)
    audit(session, admin, admin, 'operator_password_reset')
    session.commit()


def main():
    enrollment = input('Administrator enrollment: ')
    password = getpass('New password: ')
    if password != getpass('Confirm new password: '):
        raise SystemExit('Passwords do not match.')
    engine = make_engine(os.environ['DATABASE_URL'])
    try:
        with Session(engine) as session:
            reset_admin(session, enrollment, password)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    finally:
        engine.dispose()
    print('Administrator password reset. Previous credentials revoked.')


if __name__ == '__main__':
    main()
