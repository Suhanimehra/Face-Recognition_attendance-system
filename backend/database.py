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

class AttendanceSession(Base):
    __tablename__ = 'attendance_sessions'
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    opened_at: Mapped[str] = mapped_column(String(40))
    closed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)

class Attendance(Base):
    __tablename__ = 'attendance_records'
    __table_args__ = (UniqueConstraint('user_id', 'session_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    session_id: Mapped[int] = mapped_column(ForeignKey('attendance_sessions.id'))
    marked_at: Mapped[str] = mapped_column(String(40))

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
