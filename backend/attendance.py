"""Attendance roster and effective status helpers."""
from sqlalchemy import select, or_
from .database import AttendanceSession, SessionMember, Attendance, User

def active_sessions(session, user_id, timestamp):
    eligible = select(SessionMember.session_id).where(SessionMember.user_id == user_id)
    return select(AttendanceSession).where(
        AttendanceSession.closed_at.is_(None),
        or_(AttendanceSession.ends_at.is_(None), AttendanceSession.ends_at > timestamp),
        or_(AttendanceSession.roster_locked.is_(False), AttendanceSession.id.in_(eligible)),
    ).order_by(AttendanceSession.id.desc())

def effective_status(member, record, row, timestamp):
    if member and member.status: return member.status
    if record: return 'late' if row.late_at and record.marked_at > row.late_at else 'present'
    return 'absent' if row.closed_at or (row.ends_at and row.ends_at <= timestamp) else 'pending'

def roster_rows(session, row, timestamp):
    records = {r.user_id:r for r in session.scalars(select(Attendance).where(Attendance.session_id == row.id))}
    members = {m.user_id:m for m in session.scalars(select(SessionMember).where(SessionMember.session_id == row.id))}
    ids = set(records) | set(members)
    if not ids: return []
    return [(u, records.get(u.id), effective_status(members.get(u.id), records.get(u.id), row, timestamp)) for u in session.scalars(select(User).where(User.id.in_(ids)).order_by(User.name,User.id))]
