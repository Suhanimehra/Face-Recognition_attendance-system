"""Roster-based reporting; open and legacy sessions do not affect percentages."""
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, and_
from .database import AttendanceSession, SessionMember, Attendance, Subject, ClassGroup
from .attendance import effective_status

IST = timezone(timedelta(hours=5, minutes=30))

def local_time(value):
    if not value: return '—'
    try:
        dt = datetime.fromisoformat(value)
        return dt.replace(tzinfo=dt.tzinfo or timezone.utc).astimezone(IST).strftime('%d %b %Y, %H:%M IST')
    except ValueError: return value

def summarize(rows):
    counts = {s: 0 for s in ('present','late','absent','excused','pending')}
    for row in rows:
        if row['final'] and row['status'] in counts: counts[row['status']] += 1
    denominator = counts['present'] + counts['late'] + counts['absent']
    return dict(counts, total=denominator, percentage=round(100*(counts['present']+counts['late'])/denominator,1) if denominator else None)

def report_rows(db, timestamp, user_id=None):
    query = (select(AttendanceSession, SessionMember, Attendance, Subject.name, ClassGroup.name)
        .join(SessionMember, SessionMember.session_id == AttendanceSession.id)
        .outerjoin(Attendance, and_(Attendance.session_id == AttendanceSession.id, Attendance.user_id == SessionMember.user_id))
        .outerjoin(Subject, Subject.id == AttendanceSession.subject_id)
        .outerjoin(ClassGroup, ClassGroup.id == Subject.class_id)
        .where(AttendanceSession.roster_locked.is_(True)))
    if user_id is not None: query = query.where(SessionMember.user_id == user_id)
    result = []
    for row, member, record, subject, group in db.execute(query.order_by(AttendanceSession.id.desc())):
        result.append(dict(session_id=row.id, user_id=member.user_id, title=row.title, subject=subject or 'General', group=group or 'General', subject_id=row.subject_id, opened=row.opened_at, time=record.marked_at if record else None, status=effective_status(member,record,row,timestamp), final=bool(row.closed_at or (row.ends_at and row.ends_at <= timestamp))))
    return result

def by_subject(rows):
    groups = {}
    for row in rows: groups.setdefault((row['group'],row['subject']), []).append(row)
    return [dict(group=g, subject=s, **summarize(items)) for (g,s),items in sorted(groups.items())]
