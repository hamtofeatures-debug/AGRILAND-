"""Workflow order: Investment as its own step, parcel codes and full location details.

* plots: parish, village, parcel_code (unique), assessment_ref; existing parcels get codes
* investments table (stage 8). Finance figures that used to live on each assessment are copied
  into it so no history is lost. They were always benchmark estimates in UGX, so they are labelled UGX.

Revision ID: 0006
Revises: 0005
"""
import re
import secrets

import sqlalchemy as sa
from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def _letters(text, n, fallback):
    letters = re.sub(r'[^A-Za-z]', '', text or '').upper()
    return (letters[:n] or fallback)[:n].ljust(n, 'X')


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = {c['name'] for c in insp.get_columns('plots')}
    for col in (sa.Column('parish', sa.String(100)), sa.Column('village', sa.String(100)),
                sa.Column('parcel_code', sa.String(30)), sa.Column('assessment_ref', sa.String(30))):
        if col.name not in existing:
            op.add_column('plots', col.copy())

    has_region = 'region' in {c['name'] for c in sa.inspect(bind).get_columns('plots')}
    rows = bind.execute(sa.text(f"SELECT id, {'region' if has_region else 'NULL'} FROM plots WHERE parcel_code IS NULL")).fetchall()
    used = {r[0] for r in bind.execute(sa.text("SELECT parcel_code FROM plots WHERE parcel_code IS NOT NULL")).fetchall()}
    for pid, region in rows:
        while True:
            code = f'P-{_letters(region, 4, "AGRI")}-{secrets.token_hex(2).upper()}'
            if code not in used:
                used.add(code)
                break
        ref = f'AGR-{_letters(region, 3, "AGR")}-{secrets.token_hex(3).upper()}'
        bind.execute(sa.text("UPDATE plots SET parcel_code = :c, assessment_ref = :r WHERE id = :i"),
                     {'c': code, 'r': ref, 'i': pid})
    if 'ix_plots_parcel_code' not in {i['name'] for i in sa.inspect(bind).get_indexes('plots')}:
        op.create_index('ix_plots_parcel_code', 'plots', ['parcel_code'], unique=True)

    if 'investments' not in insp.get_table_names():
        op.create_table(
            'investments',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('plot_id', sa.Integer(), sa.ForeignKey('plots.id'), nullable=False),
            sa.Column('assessment_id', sa.Integer(), sa.ForeignKey('assessments.id')),
            sa.Column('crop', sa.String(80), nullable=False), sa.Column('currency', sa.String(10)),
            sa.Column('land_prep_cost', sa.Float()), sa.Column('inputs_cost', sa.Float()),
            sa.Column('labour_cost', sa.Float()), sa.Column('equipment_cost', sa.Float()),
            sa.Column('total_investment', sa.Float()), sa.Column('expected_yield_t', sa.Float()),
            sa.Column('price_per_kg', sa.Float()), sa.Column('expected_revenue', sa.Float()),
            sa.Column('net_profit', sa.Float()), sa.Column('roi_percent', sa.Float()),
            sa.Column('payback_years', sa.Float()), sa.Column('recommendation', sa.String(40)),
            sa.Column('created_at', sa.DateTime()))
        op.create_index('ix_investments_plot_id', 'investments', ['plot_id'])
        op.execute(
            "INSERT INTO investments (plot_id, assessment_id, crop, currency, total_investment, expected_revenue, "
            "net_profit, roi_percent, payback_years, recommendation, created_at) "
            "SELECT a.plot_id, a.id, a.crop, 'UGX', a.total_investment, a.projected_revenue, a.net_profit, "
            "a.roi_percent, a.payback_years, "
            "CASE WHEN a.suitability_class = 'N' OR a.roi_percent IS NULL OR a.roi_percent <= 0 THEN 'Do not invest' "
            "WHEN a.roi_percent >= 25 AND a.payback_years IS NOT NULL AND a.payback_years <= 3 THEN 'Invest' "
            "ELSE 'Proceed with caution' END, a.created_at "
            "FROM assessments a WHERE a.total_investment IS NOT NULL")


def downgrade():
    pass
