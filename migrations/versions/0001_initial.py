"""Initial P1 schema."""
from alembic import op
import sqlalchemy as sa
revision='0001'
down_revision=None
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('accounts',sa.Column('id',sa.Integer,primary_key=True),*[sa.Column(n,sa.String(size),nullable=False,unique=n in ('enrollment','email')) for n,size in [('name',200),('enrollment',200),('email',200),('branch',20),('year',10),('consent_at',40),('role',20)]],sa.Column('password_hash',sa.Text,nullable=False),sa.Column('model',sa.LargeBinary))
    op.create_table('attendance_sessions',sa.Column('id',sa.Integer,primary_key=True),sa.Column('title',sa.String(200),nullable=False),sa.Column('opened_at',sa.String(40),nullable=False),sa.Column('closed_at',sa.String(40)))
    op.create_table('attendance_records',sa.Column('id',sa.Integer,primary_key=True),sa.Column('user_id',sa.Integer,sa.ForeignKey('accounts.id'),nullable=False),sa.Column('session_id',sa.Integer,sa.ForeignKey('attendance_sessions.id'),nullable=False),sa.Column('marked_at',sa.String(40),nullable=False),sa.UniqueConstraint('user_id','session_id'))
    op.create_table('refresh_tokens',sa.Column('digest',sa.String(64),primary_key=True),sa.Column('user_id',sa.Integer,sa.ForeignKey('accounts.id',ondelete='CASCADE'),nullable=False),sa.Column('expires',sa.Integer,nullable=False))

def downgrade():
    for table in ('refresh_tokens','attendance_records','attendance_sessions','accounts'): op.drop_table(table)
