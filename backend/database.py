from sqlalchemy import create_engine, ForeignKey, String, Text, LargeBinary, UniqueConstraint, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool
from dotenv import load_dotenv

load_dotenv()
class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = 'accounts'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    enrollment: Mapped[str] = mapped_column(String(200), unique=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    branch: Mapped[str] = mapped_column(String(20))
    year: Mapped[str] = mapped_column(String(10))
    password_hash: Mapped[str] = mapped_column(Text)
    consent_at: Mapped[str] = mapped_column(String(40))
    role: Mapped[str] = mapped_column(String(20), default='student')
    model: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    approved: Mapped[bool] = mapped_column(default=True, server_default="true")
    email_verified: Mapped[bool] = mapped_column(default=True, server_default="true")
    auth_version: Mapped[int] = mapped_column(default=0, server_default="0")

class AttendanceSession(Base):
    __tablename__ = 'attendance_sessions'
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    opened_at: Mapped[str] = mapped_column(String(40))
    closed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    subject_id: Mapped[int | None] = mapped_column(ForeignKey('subjects.id'), nullable=True)
    ends_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    late_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    roster_locked: Mapped[bool] = mapped_column(default=False, server_default='false')

class Attendance(Base):
    __tablename__ = 'attendance_records'
    __table_args__ = (UniqueConstraint('user_id', 'session_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    session_id: Mapped[int] = mapped_column(ForeignKey('attendance_sessions.id'))
    marked_at: Mapped[str] = mapped_column(String(40))

class ClassGroup(Base):
    __tablename__ = 'class_groups'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)

class Subject(Base):
    __tablename__ = 'subjects'
    __table_args__ = (UniqueConstraint('class_id', 'name'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey('class_groups.id'))
    name: Mapped[str] = mapped_column(String(200))

class ClassMember(Base):
    __tablename__ = 'class_members'
    class_id: Mapped[int] = mapped_column(ForeignKey('class_groups.id'), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'), primary_key=True)

class SessionMember(Base):
    __tablename__ = 'session_members'
    session_id: Mapped[int] = mapped_column(ForeignKey('attendance_sessions.id'), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'), primary_key=True)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)

class AttendanceAudit(Base):
    __tablename__ = 'attendance_audit'
    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey('attendance_sessions.id'))
    user_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    admin_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    previous: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(500))
    changed_at: Mapped[str] = mapped_column(String(40))

class RefreshToken(Base):
    __tablename__ = 'refresh_tokens'
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('accounts.id', ondelete='CASCADE'))
    expires: Mapped[int] = mapped_column()


def make_engine(url):
    if url.startswith('postgres://'):
        url = 'postgresql+psycopg://' + url[len('postgres://'):]
    elif url.startswith('postgresql://'):
        url = 'postgresql+psycopg://' + url[len('postgresql://'):]
    options = {'pool_pre_ping': True}
    if url.startswith('sqlite'):
        options['connect_args'] = {'check_same_thread': False}
        if url.endswith(':memory:'):
            options['poolclass'] = StaticPool
    engine = create_engine(url, **options)
    if url.startswith('sqlite'):
        @event.listens_for(engine, 'connect')
        def foreign_keys(connection, _):
            connection.execute('PRAGMA foreign_keys=ON')
    return engine


class AccountToken(Base):
    __tablename__ = 'account_tokens'
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'), index=True)
    purpose: Mapped[str] = mapped_column(String(20))
    expires: Mapped[int] = mapped_column()

class AccountAudit(Base):
    __tablename__ = 'account_audit'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    action: Mapped[str] = mapped_column(String(50))
    changed_at: Mapped[str] = mapped_column(String(40))
