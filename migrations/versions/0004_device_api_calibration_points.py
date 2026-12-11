"""SoilScan device API, calibration certificates, readings tied to sampling points.

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

NEW_COLUMNS = {
    'soil_readings': [
        sa.Column('sampling_point_id', sa.Integer()), sa.Column('distance_to_point_m', sa.Float()),
        sa.Column('calibration_id', sa.Integer()), sa.Column('verification_notes', sa.Text()),
    ],
    'devices': [
        sa.Column('api_key_hash', sa.String(64)), sa.Column('key_prefix', sa.String(12)),
        sa.Column('firmware_version', sa.String(20)), sa.Column('last_seen', sa.DateTime()),
        sa.Column('last_ip', sa.String(45)), sa.Column('active_point_id', sa.Integer()),
        sa.Column('armed_lat', sa.Float()), sa.Column('armed_lng', sa.Float()),
        sa.Column('armed_accuracy_m', sa.Float()), sa.Column('armed_at', sa.DateTime()),
    ],
}


def _cols(table):
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    for table, cols in NEW_COLUMNS.items():
        existing = _cols(table)
        for col in cols:
            if col.name not in existing:
                op.add_column(table, col.copy())

    insp = sa.inspect(op.get_bind())
    if 'ix_devices_api_key_hash' not in {i['name'] for i in insp.get_indexes('devices')}:
        op.create_index('ix_devices_api_key_hash', 'devices', ['api_key_hash'], unique=True)
    for name, col in (('ix_soil_readings_sampling_point_id', 'sampling_point_id'),):
        if name not in {i['name'] for i in insp.get_indexes('soil_readings')}:
            op.create_index(name, 'soil_readings', [col])

    if 'soilscan_calibrations' not in tables:
        op.create_table(
            'soilscan_calibrations',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('device_id', sa.Integer(), sa.ForeignKey('devices.id'), nullable=False),
            sa.Column('status', sa.String(20)), sa.Column('params', sa.Text(), nullable=False),
            sa.Column('tolerances', sa.Text(), nullable=False), sa.Column('coefficients', sa.Text()),
            sa.Column('results', sa.Text()), sa.Column('token', sa.String(16)),
            sa.Column('valid_days', sa.Integer()),
            sa.Column('started_by', sa.Integer(), sa.ForeignKey('users.id')),
            sa.Column('started_at', sa.DateTime()), sa.Column('applied_at', sa.DateTime()),
            sa.Column('completed_at', sa.DateTime()), sa.Column('valid_until', sa.DateTime()),
            sa.Column('notes', sa.Text()))
        op.create_index('ix_soilscan_calibrations_device_id', 'soilscan_calibrations', ['device_id'])
    if 'soilscan_calibration_points' not in tables:
        op.create_table(
            'soilscan_calibration_points',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('calibration_id', sa.Integer(), sa.ForeignKey('soilscan_calibrations.id'), nullable=False),
            sa.Column('parameter', sa.String(30), nullable=False), sa.Column('stage', sa.String(15), nullable=False),
            sa.Column('reference_value', sa.Float(), nullable=False),
            sa.Column('measured_value', sa.Float(), nullable=False),
            sa.Column('temperature_c', sa.Float()), sa.Column('standard_label', sa.String(80)),
            sa.Column('created_at', sa.DateTime()))
        op.create_index('ix_soilscan_calibration_points_calibration_id', 'soilscan_calibration_points', ['calibration_id'])


def downgrade():
    pass
