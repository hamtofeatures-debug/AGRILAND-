"""Private parcel photos for the Land Investment Passport.

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    if 'parcel_photos' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'parcel_photos',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('plot_id', sa.Integer(), sa.ForeignKey('plots.id'), nullable=False),
        sa.Column('stored_name', sa.String(80), nullable=False),
        sa.Column('mime', sa.String(60), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('plot_id'),
        sa.UniqueConstraint('stored_name'),
    )
    op.create_index('ix_parcel_photos_plot_id', 'parcel_photos', ['plot_id'], unique=False)


def downgrade():
    op.drop_index('ix_parcel_photos_plot_id', table_name='parcel_photos')
    op.drop_table('parcel_photos')
