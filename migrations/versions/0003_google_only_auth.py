"""Google-only sign-in: remove passwords, bind accounts to a Google id.

* adds users.google_sub (unique); existing accounts are linked on their first Google login
  by verified email
* drops users.password_hash: every old password (including any published default) stops working
* disables the default admin accounts shipped with earlier versions, unless that address is the
  configured ADMIN_EMAIL (admins now sign in with Google like everyone else)

Revision ID: 0003
Revises: 0002
"""
import os

import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

LEGACY_DEFAULT_ADMINS = ('admin@agriland.app', 'admin@agriland.local', 'admin@agriland.ug')


def _user_columns():
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns('users')}


def upgrade():
    cols = _user_columns()
    if 'google_sub' not in cols:
        op.add_column('users', sa.Column('google_sub', sa.String(64)))
    indexes = {i['name'] for i in sa.inspect(op.get_bind()).get_indexes('users')}
    if 'ix_users_google_sub' not in indexes:
        op.create_index('ix_users_google_sub', 'users', ['google_sub'], unique=True)

    configured = {e.strip().lower() for e in
                  (os.environ.get('ADMIN_EMAIL', '') + ',' + os.environ.get('ADMIN_EMAILS', '')).split(',') if e.strip()}
    for email in LEGACY_DEFAULT_ADMINS:
        if email not in configured:
            op.execute(sa.text("UPDATE users SET status = 'Disabled', session_version = session_version + 1 "
                               "WHERE lower(email) = :e").bindparams(e=email))

    if 'password_hash' in cols:
        with op.batch_alter_table('users') as batch:
            batch.drop_column('password_hash')


def downgrade():
    # Passwords cannot be restored.
    pass
