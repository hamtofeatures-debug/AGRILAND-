from app import db
from app.utils import utcnow

class Plot(db.Model):
    """Land parcel / plot – works worldwide."""
    __tablename__ = 'plots'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    name = db.Column(db.String(150), nullable=False)
    owner_name = db.Column(db.String(150))
    country = db.Column(db.String(100), default='')
    region = db.Column(db.String(100), default='')      # e.g. District / State
    subregion = db.Column(db.String(100), default='')   # e.g. Sub-county / County
    parish = db.Column(db.String(100), default='')
    village = db.Column(db.String(100), default='')
    purpose = db.Column(db.String(120), default='Agricultural investment')
    parcel_code = db.Column(db.String(30), unique=True, index=True)   # e.g. P-GULU-3F9A
    assessment_ref = db.Column(db.String(30))                         # e.g. AGR-GUL-1B2C3D

    geometry = db.Column(db.Text)           # GeoJSON geometry
    center_lat = db.Column(db.Float)
    center_lng = db.Column(db.Float)
    area_ha = db.Column(db.Float)
    area_acres = db.Column(db.Float)
    perimeter_m = db.Column(db.Float)

    status = db.Column(db.String(30), default='Registered')
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    soil_readings = db.relationship('SoilReading', backref='plot', lazy=True, cascade='all, delete-orphan')
    assessments = db.relationship('Assessment', backref='plot', lazy=True, cascade='all, delete-orphan')
