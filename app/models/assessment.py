from app import db
from app.utils import utcnow

class Assessment(db.Model):
    """Land suitability + investment assessment result."""
    __tablename__ = 'assessments'

    id = db.Column(db.Integer, primary_key=True)
    plot_id = db.Column(db.Integer, db.ForeignKey('plots.id'), nullable=False)

    crop = db.Column(db.String(80), nullable=False)
    suitability_class = db.Column(db.String(10))   # S1, S2, S3, N
    score = db.Column(db.Float)
    limiting_qualities = db.Column(db.Text)        # JSON
    recommendations = db.Column(db.Text)

    mean_ndvi = db.Column(db.Float)

    # Investment summary (UGX or local currency units)
    currency = db.Column(db.String(10), default='UGX')
    total_investment = db.Column(db.Float)
    projected_revenue = db.Column(db.Float)
    net_profit = db.Column(db.Float)
    roi_percent = db.Column(db.Float)
    payback_years = db.Column(db.Float)
    report_json = db.Column(db.Text)

    method = db.Column(db.String(80), default='FAO Land Qualities')
    created_at = db.Column(db.DateTime, default=utcnow)
