"""Baseline schema (idempotent).

Creates every table that does not exist yet. Databases created by the old
`db.create_all()` + ad-hoc ALTER code already have most tables; those are left
untouched here and brought up to date by revision 0002.

Revision ID: 0001
Revises:
"""
from alembic import op
import sqlalchemy as sa

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def _has_table(name):
    return name in sa.inspect(op.get_bind()).get_table_names()


def upgrade():
    if not _has_table('audit_events'):
        op.create_table('audit_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('action', sa.String(length=80), nullable=False),
        sa.Column('detail', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id')
        )

    if not _has_table('users'):
        op.create_table('users',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('email', sa.String(length=180), nullable=False),
        sa.Column('password_hash', sa.String(length=256), nullable=False),
        sa.Column('role', sa.String(length=20), nullable=True),
        sa.Column('phone', sa.String(length=30), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=True),
        sa.Column('session_version', sa.Integer(), server_default='1', nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('users', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_users_email'), ['email'], unique=True)

    if not _has_table('chat_sessions'):
        op.create_table('chat_sessions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=160), nullable=True),
        sa.Column('is_temporary', sa.Boolean(), nullable=True),
        sa.Column('plot_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('chat_sessions', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_chat_sessions_user_id'), ['user_id'], unique=False)

    if not _has_table('devices'):
        op.create_table('devices',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('device_code', sa.String(length=50), nullable=False),
        sa.Column('label', sa.String(length=120), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=True),
        sa.Column('calibration_status', sa.String(length=50), nullable=True),
        sa.Column('owner_id', sa.Integer(), nullable=True),
        sa.Column('registered_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('device_code')
        )
        with op.batch_alter_table('devices', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_devices_owner_id'), ['owner_id'], unique=False)

    if not _has_table('plots'):
        op.create_table('plots',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('owner_name', sa.String(length=150), nullable=True),
        sa.Column('country', sa.String(length=100), nullable=True),
        sa.Column('region', sa.String(length=100), nullable=True),
        sa.Column('subregion', sa.String(length=100), nullable=True),
        sa.Column('purpose', sa.String(length=120), nullable=True),
        sa.Column('geometry', sa.Text(), nullable=True),
        sa.Column('center_lat', sa.Float(), nullable=True),
        sa.Column('center_lng', sa.Float(), nullable=True),
        sa.Column('area_ha', sa.Float(), nullable=True),
        sa.Column('area_acres', sa.Float(), nullable=True),
        sa.Column('perimeter_m', sa.Float(), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('plots', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_plots_user_id'), ['user_id'], unique=False)

    if not _has_table('assessments'):
        op.create_table('assessments',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plot_id', sa.Integer(), nullable=False),
        sa.Column('crop', sa.String(length=80), nullable=False),
        sa.Column('suitability_class', sa.String(length=10), nullable=True),
        sa.Column('score', sa.Float(), nullable=True),
        sa.Column('limiting_qualities', sa.Text(), nullable=True),
        sa.Column('recommendations', sa.Text(), nullable=True),
        sa.Column('mean_ndvi', sa.Float(), nullable=True),
        sa.Column('currency', sa.String(length=10), nullable=True),
        sa.Column('total_investment', sa.Float(), nullable=True),
        sa.Column('projected_revenue', sa.Float(), nullable=True),
        sa.Column('net_profit', sa.Float(), nullable=True),
        sa.Column('roi_percent', sa.Float(), nullable=True),
        sa.Column('payback_years', sa.Float(), nullable=True),
        sa.Column('report_json', sa.Text(), nullable=True),
        sa.Column('method', sa.String(length=80), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['plot_id'], ['plots.id'], ),
        sa.PrimaryKeyConstraint('id')
        )

    if not _has_table('chat_messages'):
        op.create_table('chat_messages',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('session_id', sa.Integer(), nullable=False),
        sa.Column('role', sa.String(length=20), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['session_id'], ['chat_sessions.id'], ),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('chat_messages', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_chat_messages_session_id'), ['session_id'], unique=False)

    if not _has_table('climate_data'):
        op.create_table('climate_data',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plot_id', sa.Integer(), nullable=False),
        sa.Column('avg_annual_rainfall_mm', sa.Float(), nullable=True),
        sa.Column('avg_temp_c', sa.Float(), nullable=True),
        sa.Column('source', sa.String(length=80), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['plot_id'], ['plots.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('plot_id')
        )

    if not _has_table('sampling_points'):
        op.create_table('sampling_points',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plot_id', sa.Integer(), nullable=False),
        sa.Column('point_code', sa.String(length=40), nullable=False),
        sa.Column('lat', sa.Float(), nullable=False),
        sa.Column('lng', sa.Float(), nullable=False),
        sa.Column('note', sa.String(length=200), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['plot_id'], ['plots.id'], ),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('sampling_points', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_sampling_points_plot_id'), ['plot_id'], unique=False)

    if not _has_table('soil_readings'):
        op.create_table('soil_readings',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plot_id', sa.Integer(), nullable=False),
        sa.Column('ph', sa.Float(), nullable=True),
        sa.Column('nitrogen', sa.Float(), nullable=True),
        sa.Column('phosphorus', sa.Float(), nullable=True),
        sa.Column('potassium', sa.Float(), nullable=True),
        sa.Column('moisture', sa.Float(), nullable=True),
        sa.Column('temperature_c', sa.Float(), nullable=True),
        sa.Column('ec_ds_m', sa.Float(), nullable=True),
        sa.Column('organic_matter', sa.Float(), nullable=True),
        sa.Column('organic_carbon', sa.Float(), nullable=True),
        sa.Column('texture', sa.String(length=50), nullable=True),
        sa.Column('soil_depth_cm', sa.Float(), nullable=True),
        sa.Column('drainage', sa.String(length=50), nullable=True),
        sa.Column('device_id', sa.String(length=50), nullable=True),
        sa.Column('measurement_mode', sa.String(length=40), nullable=True),
        sa.Column('quality_status', sa.String(length=20), nullable=True),
        sa.Column('calibration_status', sa.String(length=50), nullable=True),
        sa.Column('connection_source', sa.String(length=20), nullable=True),
        sa.Column('gps_lat', sa.Float(), nullable=True),
        sa.Column('gps_lng', sa.Float(), nullable=True),
        sa.Column('gps_accuracy_m', sa.Float(), nullable=True),
        sa.Column('source', sa.String(length=120), nullable=True),
        sa.Column('is_lab_verified', sa.Boolean(), nullable=True),
        sa.Column('recorded_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['plot_id'], ['plots.id'], ),
        sa.PrimaryKeyConstraint('id')
        )

    if not _has_table('enterprise_plans'):
        op.create_table('enterprise_plans',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('plot_id', sa.Integer(), nullable=False),
        sa.Column('assessment_id', sa.Integer(), nullable=True),
        sa.Column('enterprise_type', sa.String(length=50), nullable=False),
        sa.Column('enterprise_name', sa.String(length=120), nullable=False),
        sa.Column('production_system', sa.String(length=80), nullable=True),
        sa.Column('input_requirements', sa.Text(), nullable=True),
        sa.Column('labour_requirements', sa.Text(), nullable=True),
        sa.Column('infrastructure_requirements', sa.Text(), nullable=True),
        sa.Column('feasibility_score', sa.Float(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['assessment_id'], ['assessments.id'], ),
        sa.ForeignKeyConstraint(['plot_id'], ['plots.id'], ),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('enterprise_plans', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_enterprise_plans_plot_id'), ['plot_id'], unique=False)


def downgrade():
    with op.batch_alter_table('enterprise_plans', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_enterprise_plans_plot_id'))

    op.drop_table('enterprise_plans')
    op.drop_table('soil_readings')
    with op.batch_alter_table('sampling_points', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_sampling_points_plot_id'))

    op.drop_table('sampling_points')
    op.drop_table('climate_data')
    with op.batch_alter_table('chat_messages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_chat_messages_session_id'))

    op.drop_table('chat_messages')
    op.drop_table('assessments')
    with op.batch_alter_table('plots', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_plots_user_id'))

    op.drop_table('plots')
    with op.batch_alter_table('devices', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_devices_owner_id'))

    op.drop_table('devices')
    with op.batch_alter_table('chat_sessions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_chat_sessions_user_id'))

    op.drop_table('chat_sessions')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_users_email'))

    op.drop_table('users')
    op.drop_table('audit_events')
