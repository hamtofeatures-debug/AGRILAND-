"""Climate from the parcel's location: extra columns and honest source labels.

* adds rainy-season / min / max temperature / fetch bookkeeping columns to climate_data
* relabels values typed by users ('User / local knowledge' or empty label) as 'Entered by user'
* rows with no values at all become 'Not available'
Nothing is estimated or invented here.

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

NEW = [
    sa.Column('avg_min_temp_c', sa.Float()), sa.Column('avg_max_temp_c', sa.Float()),
    sa.Column('rainy_season_months', sa.String(100)), sa.Column('dry_season_months', sa.Integer()),
    sa.Column('source_lat', sa.Float()), sa.Column('source_lng', sa.Float()),
    sa.Column('fetched_at', sa.DateTime()), sa.Column('checked_at', sa.DateTime()),
]


def upgrade():
    existing = {c['name'] for c in sa.inspect(op.get_bind()).get_columns('climate_data')}
    for col in NEW:
        if col.name not in existing:
            op.add_column('climate_data', col.copy())
    op.execute("UPDATE climate_data SET source = 'Entered by user' "
               "WHERE (avg_annual_rainfall_mm IS NOT NULL OR avg_temp_c IS NOT NULL) "
               "AND (source IS NULL OR source = '' OR source = 'User / local knowledge')")
    op.execute("UPDATE climate_data SET source = 'Not available' "
               "WHERE avg_annual_rainfall_mm IS NULL AND avg_temp_c IS NULL")


def downgrade():
    pass
