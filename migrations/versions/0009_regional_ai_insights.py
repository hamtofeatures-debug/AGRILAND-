"""Regional soil cross-checks and cached AI recommendations.

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
from alembic import op

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    tables = sa.inspect(op.get_bind()).get_table_names()
    if 'regional_checks' not in tables:
        op.create_table(
            'regional_checks',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('plot_id', sa.Integer(), sa.ForeignKey('plots.id'), nullable=False),
            sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('assessments.id'), nullable=True),
            sa.Column('status', sa.String(30), nullable=False),
            sa.Column('verdict', sa.String(30), nullable=False),
            sa.Column('source', sa.String(120), nullable=False),
            sa.Column('result_json', sa.Text(), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False),
        )
        op.create_index('ix_regional_checks_plot_id', 'regional_checks', ['plot_id'])
    if 'ai_recommendations' not in tables:
        op.create_table(
            'ai_recommendations',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('plot_id', sa.Integer(), sa.ForeignKey('plots.id'), nullable=False),
            sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('assessments.id'), nullable=False),
            sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
            sa.Column('body', sa.Text(), nullable=False),
            sa.Column('source', sa.String(30), nullable=False),
            sa.Column('provider', sa.String(40), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
        )
        op.create_index('ix_ai_recommendations_plot_id', 'ai_recommendations', ['plot_id'])
        op.create_index('ix_ai_recommendations_assessment_id', 'ai_recommendations', ['assessment_id'])
        op.create_index('ix_ai_recommendations_user_id', 'ai_recommendations', ['user_id'])


def downgrade():
    op.drop_table('ai_recommendations')
    op.drop_table('regional_checks')
