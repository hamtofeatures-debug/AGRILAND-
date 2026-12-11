from app import db
from app.utils import utcnow


class SoilScanCalibration(db.Model):
    """One calibration attempt for one device:
    measure standards -> compute correction -> store it in the device -> verify with fresh
    standards -> pass/fail certificate (valid for `valid_days`)."""
    __tablename__ = 'soilscan_calibrations'

    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey('devices.id'), nullable=False, index=True)
    status = db.Column(db.String(20), default='Calibrating')   # Calibrating | Verifying | Passed | Failed | Cancelled
    params = db.Column(db.Text, nullable=False)                # JSON list, e.g. ["ph", "ec_ds_m"]
    tolerances = db.Column(db.Text, nullable=False)            # JSON {param: +/- allowed error}
    coefficients = db.Column(db.Text)                          # JSON {param: {gain, offset, max_residual}}
    results = db.Column(db.Text)                               # JSON verification outcome
    token = db.Column(db.String(16))                           # stored in the device; proves which calibration it carries
    valid_days = db.Column(db.Integer, default=30)
    started_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    started_at = db.Column(db.DateTime, default=utcnow)
    applied_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    valid_until = db.Column(db.DateTime)
    notes = db.Column(db.Text)

    points = db.relationship('SoilScanCalibrationPoint', backref='calibration', lazy=True,
                             cascade='all, delete-orphan')


class SoilScanCalibrationPoint(db.Model):
    __tablename__ = 'soilscan_calibration_points'

    id = db.Column(db.Integer, primary_key=True)
    calibration_id = db.Column(db.Integer, db.ForeignKey('soilscan_calibrations.id'), nullable=False, index=True)
    parameter = db.Column(db.String(30), nullable=False)       # ph, ec_ds_m, moisture_pct, ...
    stage = db.Column(db.String(15), nullable=False)           # calibration (raw reading) | verification (corrected)
    reference_value = db.Column(db.Float, nullable=False)      # known value of the standard
    measured_value = db.Column(db.Float, nullable=False)       # what the SoilScan reported
    temperature_c = db.Column(db.Float)
    standard_label = db.Column(db.String(80))
    created_at = db.Column(db.DateTime, default=utcnow)
