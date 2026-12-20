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
    purpose = db.Column(db.String(120), default='Agricultural investment')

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
    photo = db.relationship('ParcelPhoto', backref='plot', uselist=False, cascade='all, delete-orphan')


class ParcelPhoto(db.Model):
    """One private parcel photo, stored on disk rather than in the database."""
    __tablename__ = 'parcel_photos'

    id = db.Column(db.Integer, primary_key=True)
    plot_id = db.Column(db.Integer, db.ForeignKey('plots.id'), nullable=False, unique=True, index=True)
    stored_name = db.Column(db.String(80), nullable=False, unique=True)
    mime = db.Column(db.String(60), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
