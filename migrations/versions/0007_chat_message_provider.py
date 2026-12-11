"""Remember which AI provider wrote an answer (used for the per-user daily AI limit).

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    cols = [c['name'] for c in sa.inspect(op.get_bind()).get_columns('chat_messages')]
    if 'provider' not in cols:
        op.add_column('chat_messages', sa.Column('provider', sa.String(20), nullable=True))


def downgrade():
    op.drop_column('chat_messages', 'provider')
