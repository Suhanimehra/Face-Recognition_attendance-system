"""Add hashed one-time student recovery codes."""
from alembic import op
import sqlalchemy as sa
revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('accounts', sa.Column('recovery_digest', sa.String(64), nullable=True))

def downgrade():
    op.drop_column('accounts', 'recovery_digest')
