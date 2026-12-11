"""One soil profile for a parcel, built from ALL its usable sampling points.

For every sampling point the newest usable reading is taken (readings not tied to a point count as
one extra 'point' each); numeric values are then combined with the MEDIAN across points, so a single
odd point cannot swing the whole result. Rejected / Warning readings are never used.
"""
from statistics import median
from types import SimpleNamespace

from app.services.verification import USABLE

NUMERIC = ('ph', 'nitrogen', 'phosphorus', 'potassium', 'moisture', 'temperature_c', 'ec_ds_m',
           'organic_matter', 'organic_carbon', 'soil_depth_cm')
CATEGORICAL = ('texture', 'drainage')


def plot_soil(plot_id):
    """Aggregated soil for a parcel, or None when there is no usable reading."""
    from app.models.sampling import SamplingPoint
    from app.models.soil import SoilReading

    rows = (SoilReading.query.filter(SoilReading.plot_id == plot_id, SoilReading.quality_status.in_(USABLE))
            .order_by(SoilReading.recorded_at.desc(), SoilReading.id.desc()).all())
    if not rows:
        return None

    chosen, seen_points = [], set()
    for r in rows:                                   # newest first
        if r.sampling_point_id is None:
            chosen.append(r)                         # unpointed readings stand alone
        elif r.sampling_point_id not in seen_points:
            seen_points.add(r.sampling_point_id)
            chosen.append(r)                         # newest reading per point

    out = {}
    for field in NUMERIC:
        vals = [getattr(r, field) for r in chosen if getattr(r, field) is not None]
        out[field] = round(median(vals), 3) if vals else None
    for field in CATEGORICAL:
        out[field] = next((getattr(r, field) for r in chosen if getattr(r, field)), None)

    validated = sum(1 for r in chosen if r.quality_status == 'Validated')
    planned = SamplingPoint.query.filter_by(plot_id=plot_id).count()
    n_points = len(seen_points)
    if validated == len(chosen):
        quality = 'Validated'
    else:
        quality = 'Provisional'
    sources = sorted({r.measurement_mode or 'Manual' for r in chosen})
    return SimpleNamespace(
        **out, quality_status=quality,
        source=f'{len(chosen)} reading(s): ' + ', '.join(sources),
        readings_used=len(chosen), readings_validated=validated,
        points_used=n_points, points_planned=planned,
    )
