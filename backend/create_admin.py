import os
from getpass import getpass
from sqlalchemy.orm import Session
from .database import make_engine, User
from .security import password_hash
from .main import now

def main():
    enrollment=input('Admin enrollment: ').strip().upper()
    email=input('Admin email: ').strip().lower()
    password=getpass('Password (8+ characters): ')
    if not enrollment or '@' not in email or not 8<=len(password)<=128:
        raise SystemExit('Invalid credentials')
    with Session(make_engine(os.environ['DATABASE_URL'])) as session:
        session.add(User(name='Administrator',enrollment=enrollment,email=email,branch='ADMIN',year='0',password_hash=password_hash(password),consent_at=now(),role='admin'))
        session.commit()
    print('Administrator created.')

if __name__=='__main__': main()
