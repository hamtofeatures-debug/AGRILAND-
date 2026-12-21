from app import db
from app.utils import utcnow


class RegionalCheck(db.Model):
    """A SoilGrids regional estimate compared with the parcel's latest soil profile."""
    __tablename__ = 'regional_checks'

    id = db.Column(db.Integer, primary_key=True)
    plot_id = db.Column(db.Integer, db.ForeignKey('plots.id'), nullable=False, index=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey('assessments.id'), nullable=True)
    status = db.Column(db.String(30), nullable=False, default='completed')
    verdict = db.Column(db.String(30), nullable=False, default='inconclusive')
    source = db.Column(db.String(120), nullable=False, default='SoilGrids')
    result_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class AIRecommendation(db.Model):
    """A cached built-in or provider-generated recommendation for one assessment."""
    __tablename__ = 'ai_recommendations'

    id = db.Column(db.Integer, primary_key=True)
    plot_id = db.Column(db.Integer, db.ForeignKey('plots.id'), nullable=False, index=True)
    assessment_id = db.Column(db.Integer, db.ForeignKey('assessments.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    body = db.Column(db.Text, nullable=False)
    source = db.Column(db.String(30), nullable=False, default='built-in')
    provider = db.Column(db.String(40), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
