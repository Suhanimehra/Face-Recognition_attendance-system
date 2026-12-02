"""Account lifecycle; grandfather existing accounts without changing attendance."""
from alembic import op
import sqlalchemy as sa
revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    for name in ('active','approved','email_verified'):
        op.add_column('accounts', sa.Column(name, sa.Boolean, nullable=False, server_default=sa.true()))
    op.add_column('accounts', sa.Column('auth_version', sa.Integer, nullable=False, server_default='0'))
    op.create_table('account_tokens', sa.Column('digest',sa.String(64),primary_key=True),sa.Column('user_id',sa.Integer,sa.ForeignKey('accounts.id'),nullable=False),sa.Column('purpose',sa.String(20),nullable=False),sa.Column('expires',sa.Integer,nullable=False))
    op.create_index('ix_account_tokens_user_id','account_tokens',['user_id'])
    op.create_table('account_audit',sa.Column('id',sa.Integer,primary_key=True),sa.Column('user_id',sa.Integer,sa.ForeignKey('accounts.id'),nullable=False),sa.Column('actor_id',sa.Integer,sa.ForeignKey('accounts.id'),nullable=False),sa.Column('action',sa.String(50),nullable=False),sa.Column('changed_at',sa.String(40),nullable=False))
    op.create_index('ix_account_audit_user_id','account_audit',['user_id'])
    op.execute('DELETE FROM refresh_tokens')


def downgrade():
    raise RuntimeError('Restore a pre-P6 backup instead of deleting account audit history.')
