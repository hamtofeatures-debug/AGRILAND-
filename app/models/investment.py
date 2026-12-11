from app import db
from app.utils import utcnow


class InvestmentScenario(db.Model):
    """Stage 8 of the workflow: the cost / revenue estimate for one assessed crop on one parcel.
    Figures are benchmark estimates in Uganda shillings (UGX); see services/financial_engine.py."""
    __tablename__ = 'investments'

    id = db.Column(db.Integer, primary_key=True)
    plot_id = db.Column(db.Integer, db.ForeignKey('plots.id'), nullable=False, index=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey('assessments.id'), nullable=True)
    crop = db.Column(db.String(80), nullable=False)
    currency = db.Column(db.String(10), default='UGX')
    land_prep_cost = db.Column(db.Float)
    inputs_cost = db.Column(db.Float)
    labour_cost = db.Column(db.Float)
    equipment_cost = db.Column(db.Float)
    total_investment = db.Column(db.Float)
    expected_yield_t = db.Column(db.Float)
    price_per_kg = db.Column(db.Float)
    expected_revenue = db.Column(db.Float)
    net_profit = db.Column(db.Float)
    roi_percent = db.Column(db.Float)
    payback_years = db.Column(db.Float)
    recommendation = db.Column(db.String(40))      # Invest | Proceed with caution | Do not invest
    created_at = db.Column(db.DateTime, default=utcnow)
