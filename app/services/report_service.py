"""Land Investment Passport PDF (wraps long text and paginates)."""
from io import BytesIO

from app.utils import utcnow

DISCLAIMER = ('Decision-support summary with indicative figures (benchmark costs, yields and prices). '
              'It is not a legal title deed, formal land evaluation or loan appraisal.')


def build_passport_pdf(plot, soil, assessment, enterprise=None, climate=None, investment=None, workflow=None):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    left, right, bottom = 2 * cm, width - 2 * cm, 2.2 * cm
    state = {'y': height - 2 * cm, 'page': 1}

    def footer():
        c.setFont('Helvetica', 7)
        c.drawString(left, 1.2 * cm, 'AGRILAND – indicative decision support only')
        c.drawRightString(right, 1.2 * cm, f'Page {state["page"]}')

    def new_page():
        footer()
        c.showPage()
        state['page'] += 1
        state['y'] = height - 2 * cm

    def line(text, size=11, gap=None, font='Helvetica', indent=0):
        gap = gap or size + 5
        c.setFont(font, size)
        for part in simpleSplit(str(text), font, size, right - left - indent) or ['']:
            if state['y'] < bottom:
                new_page()
                c.setFont(font, size)
            c.drawString(left + indent, state['y'], part)
            state['y'] -= gap

    def heading(text):
        state['y'] -= 6
        line(text, 12, 18, 'Helvetica-Bold')

    def val(x):
        return '—' if x is None or x == '' else x

    line('AGRILAND – Land Investment Passport', 16, 24, 'Helvetica-Bold')
    line(f'Generated: {utcnow().strftime("%Y-%m-%d %H:%M")} UTC', 9)
    heading(f'Parcel: {plot.name}')
    if getattr(plot, 'parcel_code', None):
        line(f'Parcel code: {plot.parcel_code}   Reference: {val(plot.assessment_ref)}', 9, 12)
    line(f'Owner: {val(plot.owner_name)}')
    line(f'Location: {", ".join(x for x in (plot.village, plot.parish, plot.subregion, plot.region, plot.country) if x) or "—"}')
    line(f'Area: {plot.area_ha or 0} ha   Perimeter: {plot.perimeter_m or 0} m')

    heading('Soil (latest usable reading)')
    if soil:
        line(f'pH {val(soil.ph)}   N {val(soil.nitrogen)}   P {val(soil.phosphorus)}   K {val(soil.potassium)}')
        line(f'Moisture {val(soil.moisture)}%   Texture {val(soil.texture)}   Drainage {val(soil.drainage)}')
        line(f'Source: {val(soil.source)}   Quality: {val(soil.quality_status)}')
        if soil.quality_status != 'Validated':
            line('This reading has not been verified. Confirm before investing.', 9)
    else:
        line('No soil reading yet')

    heading('Climate')
    if climate is not None and (climate.avg_annual_rainfall_mm is not None or climate.avg_temp_c is not None):
        rain = f'{climate.avg_annual_rainfall_mm:g} mm/yr' if climate.avg_annual_rainfall_mm is not None else 'not available'
        temp = f'{climate.avg_temp_c:g} C' if climate.avg_temp_c is not None else 'not available'
        line(f'Rainfall: {rain}   Average temperature: {temp}')
        if climate.rainy_season_months:
            line(f'Rainy months (50 mm or more): {climate.rainy_season_months}   Longest dry spell: {val(climate.dry_season_months)} months', 9, 12)
        line(f'Source: {val(climate.source)}', 9, 12)
        if climate.source and climate.source.startswith('NASA POWER'):
            line('Regional long-term average for a grid of about 55 km, not measured on this parcel.', 8, 11)
    else:
        line('Not available')

    heading('Assessment')
    if assessment:
        line(f'Crop: {assessment.crop}   Class: {val(assessment.suitability_class)}   Score: {val(assessment.score)}')
        if assessment.recommendations:
            line('Advice:', 11)
            for part in str(assessment.recommendations)[:1200].split(';'):
                if part.strip():
                    line(f'- {part.strip()}', 9, 12, indent=8)
    else:
        line('No assessment yet')

    heading('Investment estimate (UGX)')
    if investment:
        line(f'Crop: {investment.crop}   Total cost: {val(investment.total_investment)}   Revenue: {val(investment.expected_revenue)}')
        line(f'Net profit: {val(investment.net_profit)}   ROI: {val(investment.roi_percent)}%   Payback: {val(investment.payback_years)} years')
        line(f'Recommendation: {val(investment.recommendation)} (indicative)', 11, 16, 'Helvetica-Bold')
    else:
        line('No investment estimate yet')

    heading('Enterprise plan')
    if enterprise:
        line(f'{enterprise.enterprise_name} ({enterprise.enterprise_type})')
        line(f'System: {enterprise.production_system}   Feasibility: {val(enterprise.feasibility_score)}')
        line(f'Inputs: {val(enterprise.input_requirements)}', 9, 12)
        line(f'Labour: {val(enterprise.labour_requirements)}', 9, 12)
        line(f'Infrastructure: {val(enterprise.infrastructure_requirements)}', 9, 12)
    else:
        line('No enterprise plan yet')

    if workflow:
        heading(f'Workflow: {workflow["completed"]} of {workflow["total"]} steps complete')
        for st in workflow['stages']:
            mark = '[x]' if st['status'] in ('done', 'attention') else '[ ]'
            line(f'{mark} {st["number"]}. {st["label"]}: {st["detail"]}', 9, 12)

    state['y'] -= 10
    line('Method: FAO Land Qualities (AGRILAND)', 9)
    line(DISCLAIMER, 8, 11)
    footer()
    c.showPage()
    c.save()
    buf.seek(0)
    return buf
