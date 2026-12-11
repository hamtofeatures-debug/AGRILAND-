"""Simple in-app alerts for the logged-in user (own parcels only)."""
from app.security import latest_usable_soil, plots_query_for_user


def build_alerts(user):
    from app.models.assessment import Assessment
    from app.models.land import Plot

    alerts = []
    if not user or not getattr(user, 'is_authenticated', False):
        return alerts

    plots = plots_query_for_user().order_by(Plot.created_at.desc()).limit(20).all()
    if not plots:
        return [{'level': 'info', 'icon': 'fa-location-dot',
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
