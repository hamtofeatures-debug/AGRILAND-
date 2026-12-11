from app import db
from app.utils import utcnow

class SoilReading(db.Model):
    """
    Soil reading – compatible with SoilScan Mini workflow from Master Package.
    Modes: Direct Probe (device), Manual entry, Lab analysis.
    """
    __tablename__ = 'soil_readings'

    id = db.Column(db.Integer, primary_key=True)
    plot_id = db.Column(db.Integer, db.ForeignKey('plots.id'), nullable=False)
    sampling_point_id = db.Column(db.Integer, db.ForeignKey('sampling_points.id'), nullable=True, index=True)

    # Core values
    ph = db.Column(db.Float)
    nitrogen = db.Column(db.Float)          # ppm / mg/kg
    phosphorus = db.Column(db.Float)
    potassium = db.Column(db.Float)
    moisture = db.Column(db.Float)          # %
    temperature_c = db.Column(db.Float)
    ec_ds_m = db.Column(db.Float)           # electrical conductivity
    organic_matter = db.Column(db.Float)    # %
    organic_carbon = db.Column(db.Float)    # %
    texture = db.Column(db.String(50))
    soil_depth_cm = db.Column(db.Float)
    drainage = db.Column(db.String(50))

    # SoilScan workflow fields
    device_id = db.Column(db.String(50))  # set only when a registered device is linked
    measurement_mode = db.Column(db.String(40), default='Manual')  # Direct Probe | Manual | Lab Analysis
    quality_status = db.Column(db.String(20), default='Provisional')  # Validated | Provisional | Warning | Rejected
    calibration_status = db.Column(db.String(50))  # copied from the registered device, if any
    connection_source = db.Column(db.String(20), default='Manual')  # Bluetooth | USB | Wi-Fi | Manual
    gps_lat = db.Column(db.Float)
    gps_lng = db.Column(db.Float)
    gps_accuracy_m = db.Column(db.Float)
    distance_to_point_m = db.Column(db.Float)     # metres between the GPS fix and the planned sampling point
    calibration_id = db.Column(db.Integer, db.ForeignKey('soilscan_calibrations.id'), nullable=True)
    verification_notes = db.Column(db.Text)       # why the reading is Validated / Provisional / Warning

    source = db.Column(db.String(120), default='Manual entry')
    is_lab_verified = db.Column(db.Boolean, default=False)
    recorded_at = db.Column(db.DateTime, default=utcnow)
