"""Remove unused self-service recovery codes."""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_column('accounts', 'recovery_digest')


def downgrade():
    # Previously issued codes are deliberately not restored.
    op.add_column('accounts', sa.Column('recovery_digest', sa.String(64), nullable=True))
