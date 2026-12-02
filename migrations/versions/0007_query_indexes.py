"""Add indexes for attendance history, rosters, session reports and tokens."""
from alembic import op
revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None

INDEXES = (
    ('ix_session_members_user_id', 'session_members', ['user_id']),
    ('ix_class_members_user_id', 'class_members', ['user_id']),
    ('ix_attendance_records_session_id', 'attendance_records', ['session_id']),
    ('ix_attendance_sessions_subject_id', 'attendance_sessions', ['subject_id']),
    ('ix_attendance_audit_session_id', 'attendance_audit', ['session_id']),
    ('ix_refresh_tokens_user_id', 'refresh_tokens', ['user_id']),
)

def upgrade():
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns)

def downgrade():
    for name, table, _ in reversed(INDEXES):
        op.drop_index(name, table_name=table)
