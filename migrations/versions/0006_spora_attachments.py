"""SPORA photo / video attachments.

Adds the spora_attachments table. The files themselves are stored on disk, outside the database.

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    if 'spora_attachments' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'spora_attachments',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('message_id', sa.Integer(), sa.ForeignKey('chat_messages.id'), nullable=True),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('mime', sa.String(60), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('stored_name', sa.String(80), nullable=False),
        sa.Column('created_at', sa.DateTime()),
    )
    op.create_index('ix_spora_attachments_user_id', 'spora_attachments', ['user_id'])
    op.create_index('ix_spora_attachments_message_id', 'spora_attachments', ['message_id'])


def downgrade():
    op.drop_table('spora_attachments')
