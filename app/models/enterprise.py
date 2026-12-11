from app import db
from app.utils import utcnow

class EnterprisePlan(db.Model):
    """
    Master Package-style enterprise plan for a parcel.
    Sits between suitability and investment: what farm business will run here?
    """
    __tablename__ = 'enterprise_plans'

    id = db.Column(db.Integer, primary_key=True)
    plot_id = db.Column(db.Integer, db.ForeignKey('plots.id'), nullable=False, index=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey('assessments.id'), nullable=True)

    enterprise_type = db.Column(db.String(50), nullable=False, default='Crop Production')
    # Crop Production | Livestock Enterprise | Mixed Farming
    enterprise_name = db.Column(db.String(120), nullable=False)
    production_system = db.Column(db.String(80), default='Commercial Rainfed')
    # e.g. Commercial Rainfed, Irrigated, Smallholder, Mechanized

    input_requirements = db.Column(db.Text)
    labour_requirements = db.Column(db.Text)
    infrastructure_requirements = db.Column(db.Text)

    feasibility_score = db.Column(db.Float, default=70.0)
    notes = db.Column(db.Text)

    created_at = db.Column(db.DateTime, default=utcnow)

    plot = db.relationship('Plot', backref=db.backref('enterprises', lazy=True, cascade='all, delete-orphan'))
