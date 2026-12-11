from app import db
from app.utils import utcnow

class SamplingPoint(db.Model):
    """Planned soil sampling location on a parcel (Master Package style)."""
    __tablename__ = 'sampling_points'

    id = db.Column(db.Integer, primary_key=True)
    plot_id = db.Column(db.Integer, db.ForeignKey('plots.id'), nullable=False, index=True)
    point_code = db.Column(db.String(40), nullable=False)  # e.g. P1, P2
    lat = db.Column(db.Float, nullable=False)
    lng = db.Column(db.Float, nullable=False)
    note = db.Column(db.String(200))
    status = db.Column(db.String(30), default='Planned')  # Planned | Sampled | Skipped
    created_at = db.Column(db.DateTime, default=utcnow)

    plot = db.relationship('Plot', backref=db.backref('sampling_points', lazy=True, cascade='all, delete-orphan'))


class ClimateData(db.Model):
    """Climate of a parcel. Values only ever come from (a) a real dataset fetched for the parcel's
    location or (b) the user; `source` says which. A missing value stays empty ("Not available"):
    nothing is ever estimated or filled in with a default."""
    __tablename__ = 'climate_data'

    id = db.Column(db.Integer, primary_key=True)
    plot_id = db.Column(db.Integer, db.ForeignKey('plots.id'), nullable=False, unique=True)
    avg_annual_rainfall_mm = db.Column(db.Float)
    avg_temp_c = db.Column(db.Float)
    avg_min_temp_c = db.Column(db.Float)
    avg_max_temp_c = db.Column(db.Float)
    rainy_season_months = db.Column(db.String(100))   # months with at least 50 mm, e.g. "Mar, Apr, May"
    dry_season_months = db.Column(db.Integer)         # longest run of months under 50 mm
    source = db.Column(db.String(80), default='Not available')
    source_lat = db.Column(db.Float)                  # location the dataset was requested for
    source_lng = db.Column(db.Float)
    fetched_at = db.Column(db.DateTime)               # when values were last fetched successfully
    checked_at = db.Column(db.DateTime)               # last attempt (successful or not)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)


class AuditEvent(db.Model):
    __tablename__ = 'audit_events'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer)
    action = db.Column(db.String(80), nullable=False)
    detail = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utcnow)


class Device(db.Model):
    """Registered SoilScan Mini (or similar) device."""
    __tablename__ = 'devices'

    id = db.Column(db.Integer, primary_key=True)
    device_code = db.Column(db.String(50), unique=True, nullable=False)
    label = db.Column(db.String(120), default='SoilScan Mini')
    status = db.Column(db.String(30), default='Active')  # Active | Retired
    calibration_status = db.Column(db.String(50), default='Not calibrated')
    owner_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    registered_at = db.Column(db.DateTime, default=utcnow)

    # Wi-Fi sync: the device authenticates with a key; only its SHA-256 hash is stored
    api_key_hash = db.Column(db.String(64), unique=True, index=True)
    key_prefix = db.Column(db.String(12))
    firmware_version = db.Column(db.String(20))
    last_seen = db.Column(db.DateTime)
    last_ip = db.Column(db.String(45))
    # "Armed" by the phone for ONE reading at a planned sampling point (the device has no GPS)
    active_point_id = db.Column(db.Integer, db.ForeignKey('sampling_points.id'), nullable=True)
    armed_lat = db.Column(db.Float)
    armed_lng = db.Column(db.Float)
    armed_accuracy_m = db.Column(db.Float)
    armed_at = db.Column(db.DateTime)
