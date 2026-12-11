"""SPORA: remember what each answer was about, and let farmers vote on answers.

Used for follow-up questions and for a privacy-safe quality summary (counts only).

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
    existing = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('chat_messages')}
    if 'intent' not in existing:
        op.add_column('chat_messages', sa.Column('intent', sa.String(40)))
    if 'feedback' not in existing:
        op.add_column('chat_messages', sa.Column('feedback', sa.SmallInteger()))
    if 'ix_chat_messages_intent' not in {i['name'] for i in sa.inspect(op.get_bind()).get_indexes('chat_messages')}:
        op.create_index('ix_chat_messages_intent', 'chat_messages', ['intent'])


def downgrade():
    pass
