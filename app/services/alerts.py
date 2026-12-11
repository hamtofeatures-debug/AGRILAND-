"""Simple in-app alerts for the logged-in user (own parcels only)."""
from app.security import latest_usable_soil, plots_query_for_user


def build_alerts(user):
    from app.models.assessment import Assessment
    from app.models.land import Plot

    alerts = []
    if not user or not getattr(user, 'is_authenticated', False):
        return alerts

    alerts.extend(_device_alerts(user))
    plots = plots_query_for_user().order_by(Plot.created_at.desc()).limit(20).all()
    if not plots:
        return alerts + [{'level': 'info', 'icon': 'fa-location-dot',
                          'text': 'Map your first parcel to start soil testing.', 'url': '#map'}]

    for p in plots[:5]:
        soil = latest_usable_soil(p.id)
        if not soil:
            alerts.append({'level': 'warning', 'icon': 'fa-flask',
                           'text': f'No soil reading yet for “{p.name}”.', 'url': '#soil'})
            continue
        assess = (Assessment.query.filter_by(plot_id=p.id)
                  .order_by(Assessment.created_at.desc()).first())
        if not assess:
            alerts.append({'level': 'info', 'icon': 'fa-chart-simple',
                           'text': f'Run suitability assessment for “{p.name}”.', 'url': '#assess'})
        elif assess.suitability_class in ('S3', 'N'):
            alerts.append({'level': 'warning', 'icon': 'fa-triangle-exclamation',
                           'text': f'“{p.name}” is class {assess.suitability_class} for {assess.crop}.',
                           'url': '#assess'})
    return alerts[:8]


def _device_alerts(user):
    """Calibration of the farmer's own SoilScans: a reading is only accepted from a calibrated device."""
    from app.models.sampling import Device
    from app.services import calibration as calsvc
    out = []
    for dev in Device.query.filter_by(owner_id=user.id, status='Active').all():
        st = calsvc.device_state(dev)
        if st['state'] == 'Expires soon':
            out.append({'level': 'warning', 'icon': 'fa-microchip', 'url': '#setsoilscan',
                        'text': f'Calibration of SoilScan {dev.device_code} expires in {st["days_left"]} day(s). Ask an administrator to recalibrate it.'})
        elif st['state'] == 'Expired':
            out.append({'level': 'danger', 'icon': 'fa-microchip', 'url': '#setsoilscan',
                        'text': f'SoilScan {dev.device_code} is out of calibration: its readings are refused until it is recalibrated.'})
        elif st['state'] == 'Not calibrated':
            out.append({'level': 'warning', 'icon': 'fa-microchip', 'url': '#setsoilscan',
                        'text': f'SoilScan {dev.device_code} has not been calibrated yet: its readings are refused until it is.'})
    return out
