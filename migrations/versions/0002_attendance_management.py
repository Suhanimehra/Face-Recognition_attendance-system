"""Class membership, session rosters and attendance corrections."""
from alembic import op
import sqlalchemy as sa
revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

def upgrade():
    op.create_table('class_groups', sa.Column('id',sa.Integer,primary_key=True),sa.Column('name',sa.String(200),nullable=False,unique=True))
    op.create_table('subjects',sa.Column('id',sa.Integer,primary_key=True),sa.Column('class_id',sa.Integer,sa.ForeignKey('class_groups.id'),nullable=False),sa.Column('name',sa.String(200),nullable=False),sa.UniqueConstraint('class_id','name'))
    op.create_table('class_members',sa.Column('class_id',sa.Integer,sa.ForeignKey('class_groups.id'),primary_key=True),sa.Column('user_id',sa.Integer,sa.ForeignKey('accounts.id'),primary_key=True))
    if op.get_bind().dialect.name == 'sqlite':
        op.execute('ALTER TABLE attendance_sessions ADD COLUMN subject_id INTEGER REFERENCES subjects(id)')
    else:
        op.add_column('attendance_sessions',sa.Column('subject_id',sa.Integer,sa.ForeignKey('subjects.id',name='fk_session_subject')))
    op.add_column('attendance_sessions',sa.Column('ends_at',sa.String(40)))
    op.add_column('attendance_sessions',sa.Column('late_at',sa.String(40)))
    op.add_column('attendance_sessions',sa.Column('roster_locked',sa.Boolean,nullable=False,server_default=sa.false()))
    # Old sessions have no known roster. Close them without fabricating absences.
    from datetime import datetime, timezone
    sessions=sa.table('attendance_sessions',sa.column('closed_at',sa.String(40)))
    op.execute(sessions.update().where(sessions.c.closed_at.is_(None)).values(closed_at=datetime.now(timezone.utc).isoformat()))
    op.create_table('session_members',sa.Column('session_id',sa.Integer,sa.ForeignKey('attendance_sessions.id'),primary_key=True),sa.Column('user_id',sa.Integer,sa.ForeignKey('accounts.id'),primary_key=True),sa.Column('status',sa.String(20)))
    op.create_table('attendance_audit',sa.Column('id',sa.Integer,primary_key=True),*[sa.Column(n,sa.Integer,sa.ForeignKey(t),nullable=False) for n,t in [('session_id','attendance_sessions.id'),('user_id','accounts.id'),('admin_id','accounts.id')]],sa.Column('previous',sa.String(20),nullable=False),sa.Column('status',sa.String(20),nullable=False),sa.Column('reason',sa.String(500),nullable=False),sa.Column('changed_at',sa.String(40),nullable=False))

def downgrade():
    raise RuntimeError('P5 downgrade would destroy roster and audit history; restore a pre-P5 backup instead.')
