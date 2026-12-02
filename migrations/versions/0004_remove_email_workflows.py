"""Remove obsolete email token storage and approval flags."""
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_table('account_tokens')
    op.drop_column('accounts', 'approved')
    op.drop_column('accounts', 'email_verified')


def downgrade():
    raise RuntimeError('Restore a pre-P6.1 backup; removed tokens cannot be recovered.')
