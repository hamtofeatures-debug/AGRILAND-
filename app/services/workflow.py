"""The AGRILAND workflow, in the same chronological order as the Master Package:

    1 Map boundary -> 2 Sampling plan -> 3 Soil survey -> 4 Soil quality check -> 5 Climate
    -> 6 Suitability -> 7 Enterprise -> 8 Investment -> 9 Passport

Every status is computed from the parcel's real data each time (nothing is stored), so it can never
go stale. Statuses: done | attention (done, with a caveat) | active (the next step) | pending | locked.
`locked` only where a step really cannot run yet (it needs data from an earlier step).
"""
from app.security import missing_soil_inputs

STAGES = [
    ('boundary', 'Map boundary', 'map'),
    ('sampling', 'Sampling plan', 'map'),
    ('soil', 'Soil survey', 'soil'),
    ('qa', 'Soil quality check', 'soil'),
    ('climate', 'Climate', 'climate'),
    ('suitability', 'Suitability', 'assess'),
    ('enterprise', 'Enterprise', 'enterprise'),
    ('investment', 'Investment', 'investment'),
    ('passport', 'Passport', 'reports'),
]
PASSED = ('done', 'attention')


def _latest(model, plot_id, order_col):
    return model.query.filter_by(plot_id=plot_id).order_by(order_col.desc()).first()


def compute(plot):
    """Return the workflow of a parcel as {'stages': [...], 'completed': n, 'total': 9, 'next': stage|None}."""
    from app.models import Assessment, EnterprisePlan, InvestmentScenario
    from app.models.sampling import SamplingPoint
    from app.services import climate as climatesvc
    from app.services.soil_aggregate import plot_soil

    points = SamplingPoint.query.filter_by(plot_id=plot.id).all()
    sampled = sum(1 for p in points if p.status == 'Sampled')
    soil = plot_soil(plot.id)
    missing = missing_soil_inputs(soil) if soil else ['soil readings']
    climate = climatesvc.get_row(plot.id)
    assessment = _latest(Assessment, plot.id, Assessment.created_at)
    enterprise = _latest(EnterprisePlan, plot.id, EnterprisePlan.created_at)
    investment = _latest(InvestmentScenario, plot.id, InvestmentScenario.created_at)

    s = {}   # key -> (status, detail)
    s['boundary'] = ('done', f'{plot.name} · {plot.area_ha or 0:.2f} ha')
    s['sampling'] = (('done', f'{len(points)} points planned, {sampled} sampled') if points
                     else ('pending', 'Plan the sampling points on the map'))

    if soil and not missing:
        planned = f' of {len(points)} planned points' if points else ''
        s['soil'] = ('done', f'{soil.points_used or soil.readings_used} point(s){planned} measured'
                     if soil.points_used else f'{soil.readings_used} reading(s)')
    elif soil:
        s['soil'] = ('pending', 'Still needed: ' + ', '.join(missing))
    else:
        s['soil'] = ('pending', 'No soil readings yet')

    if soil and not missing:
        unverified = soil.readings_used - soil.readings_validated
        s['qa'] = (('done', 'All readings verified by the system') if not unverified else
                   ('attention', f'{unverified} of {soil.readings_used} reading(s) not verified (flagged in the results)'))
    else:
        s['qa'] = ('pending', 'Needs the soil survey first')

    if climate is not None and climate.avg_annual_rainfall_mm is not None:
        s['climate'] = ('done', f'{climate.avg_annual_rainfall_mm:g} mm/yr · {climate.source}')
    else:
        s['climate'] = ('pending', 'Not available yet: fill it from the location or enter it')

    if assessment:
        s['suitability'] = ('done', f'{assessment.crop}: class {assessment.suitability_class} (score {assessment.score})')
    elif missing:
        s['suitability'] = ('locked', 'Needs soil readings first' if soil is None else 'Needs soil data first: ' + ', '.join(missing))
    else:
        s['suitability'] = ('pending', 'Choose a crop and run the assessment')

    if enterprise:
        s['enterprise'] = ('done', f'{enterprise.enterprise_name} ({enterprise.enterprise_type})')
    elif not assessment:
        s['enterprise'] = ('locked', 'Run the suitability assessment first')
    else:
        s['enterprise'] = ('pending', 'Plan the farm enterprise')

    if investment:
        s['investment'] = ('done', f'{investment.crop}: ROI {investment.roi_percent:g}% · {investment.recommendation}')
    elif not assessment:
        s['investment'] = ('locked', 'Run the suitability assessment first')
    else:
        s['investment'] = ('pending', 'Estimate cost, revenue and ROI')

    before_passport = sum(1 for k, _l, _v in STAGES[:-1] if s[k][0] in PASSED)
    complete = all(s[k][0] in PASSED for k in ('suitability', 'enterprise', 'investment'))
    s['passport'] = (('done', 'All steps complete: download the passport') if complete
                     else ('pending', f'{before_passport} of 8 steps complete. The passport shows what is still missing'))

    stages, next_stage = [], None
    for i, (key, label, view) in enumerate(STAGES, 1):
        status, detail = s[key]
        if status not in PASSED and status != 'locked' and next_stage is None:
            status = 'active'
        row = {'key': key, 'number': i, 'label': label, 'status': status, 'detail': detail, 'view': view}
        if status == 'active':
            next_stage = row
        stages.append(row)
    return {'stages': stages, 'completed': sum(1 for r in stages if r['status'] in PASSED),
            'total': len(stages), 'next': next_stage,
            'parcel': {'id': plot.id, 'name': plot.name, 'parcel_code': plot.parcel_code}}
