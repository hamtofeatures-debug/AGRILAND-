"""Bring older databases up to date + remove demo data.

* adds any column an older database is missing (legacy ad-hoc ALTERs, plots.user_id,
  users.session_version, devices.owner_id)
* deletes soil readings flagged as simulated/demo and drops the is_simulated column
* clears fabricated device/calibration claims on manual and lab readings

Safe to run on a fresh database (everything is a no-op there).

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

NEW_COLUMNS = {
    'users': [
        sa.Column('role', sa.String(20), server_default='user'),
        sa.Column('phone', sa.String(30)),
        sa.Column('status', sa.String(20), server_default='Active'),
        sa.Column('session_version', sa.Integer(), nullable=False, server_default='1'),
    ],
    'plots': [sa.Column('user_id', sa.Integer())],
    'devices': [sa.Column('owner_id', sa.Integer())],
    'soil_readings': [
        sa.Column('temperature_c', sa.Float()), sa.Column('ec_ds_m', sa.Float()),
        sa.Column('device_id', sa.String(50)), sa.Column('measurement_mode', sa.String(40)),
        sa.Column('quality_status', sa.String(20)), sa.Column('calibration_status', sa.String(50)),
        sa.Column('connection_source', sa.String(20)), sa.Column('gps_lat', sa.Float()),
        sa.Column('gps_lng', sa.Float()), sa.Column('gps_accuracy_m', sa.Float()),
    ],
}


def _columns(table):
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    insp = sa.inspect(op.get_bind())
    tables = set(insp.get_table_names())

    for table, cols in NEW_COLUMNS.items():
        if table not in tables:
            continue
        existing = _columns(table)
        for col in cols:
            if col.name not in existing:
                op.add_column(table, col.copy())

    if 'soil_readings' in tables:
        existing = _columns('soil_readings')
        if 'is_simulated' in existing:
            op.execute("DELETE FROM soil_readings WHERE is_simulated = 1")
            with op.batch_alter_table('soil_readings') as batch:
                batch.drop_column('is_simulated')
        # Manual / lab entries never came from a registered device
        op.execute(
            "UPDATE soil_readings SET device_id = NULL, calibration_status = NULL "
            "WHERE measurement_mode IS NULL OR measurement_mode IN ('Manual', 'Lab Analysis')")


def downgrade():
    # Data cleanup is not reversible; added columns are harmless to keep.
    pass
