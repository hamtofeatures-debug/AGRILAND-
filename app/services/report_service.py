"""Branded Land Investment Passport PDF."""
from io import BytesIO
from xml.sax.saxutils import escape, quoteattr

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.utils import utcnow

DISCLAIMER = ('Decision-support summary with indicative figures (benchmark costs, yields and prices). '
              'It is not a legal title deed, formal land evaluation or loan appraisal.')

GREEN_950 = colors.HexColor('#0B3A1A')
GREEN_800 = colors.HexColor('#14602B')
GREEN_700 = colors.HexColor('#1B7A35')
GREEN_100 = colors.HexColor('#E6F4E4')
GREEN_50 = colors.HexColor('#F4F9F2')
INK = colors.HexColor('#0B2613')
MUTED = colors.HexColor('#485B4C')
HAIR = colors.HexColor('#D4E1D1')
AMBER = colors.HexColor('#8C5300')
AMBER_BG = colors.HexColor('#FFF7E6')
GOLD = colors.HexColor('#D8C04A')
PAGE_WIDTH, PAGE_HEIGHT = A4
CONTENT_WIDTH = PAGE_WIDTH - 72
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
CLASS_TEXT = {
    'S1': 'Highly suitable', 'S2': 'Moderately suitable',
    'S3': 'Marginally suitable', 'N': 'Not suitable',
}


def _style(name, **kwargs):
    options = dict(fontName='Helvetica', fontSize=9, leading=12, textColor=INK)
    options.update(kwargs)
    return ParagraphStyle(name, **options)


BODY = _style('PassportBody')
SMALL = _style('PassportSmall', fontSize=8, leading=10, textColor=MUTED)
LABEL = _style('PassportLabel', fontSize=8, leading=10, textColor=MUTED)
VALUE = _style('PassportValue', fontName='Helvetica-Bold', fontSize=9, leading=11)
SECTION = _style('PassportSection', fontName='Helvetica-Bold', fontSize=11, leading=14,
                 textColor=GREEN_950, spaceAfter=3)
SECTION_SMALL = _style('PassportSectionSmall', fontName='Helvetica-Bold', fontSize=9, leading=11,
                       textColor=GREEN_950, spaceAfter=2)
BADGE = _style('PassportBadge', fontSize=8, leading=10, textColor=GREEN_800, alignment=TA_RIGHT)
PARCEL = _style('PassportParcel', fontName='Helvetica-Bold', fontSize=20, leading=22)
GRADE = _style('PassportGrade', fontName='Helvetica-Bold', fontSize=30, leading=32,
               alignment=TA_CENTER, textColor=GREEN_800)
CENTER_BODY = _style('PassportCenterBody', alignment=TA_CENTER)
CENTER_SMALL = _style('PassportCenterSmall', fontSize=8, leading=10, textColor=MUTED, alignment=TA_CENTER)
RIGHT_SMALL = _style('PassportRightSmall', fontSize=8, leading=10, textColor=MUTED, alignment=TA_RIGHT)
METRIC = _style('PassportMetric', fontName='Helvetica-Bold', fontSize=11, leading=13,
                alignment=TA_CENTER, textColor=GREEN_800)
SOIL_LABEL = _style('PassportSoilLabel', fontSize=8, leading=10, textColor=MUTED)
SOIL_VALUE = _style('PassportSoilValue', fontName='Courier-Bold', fontSize=12, leading=14)
ENTERPRISE_NAME = _style('PassportEnterpriseName', fontName='Helvetica-Bold', fontSize=11, leading=13,
                         textColor=GREEN_950)
MONTH_ON = _style('PassportMonthOn', fontSize=8, leading=9, alignment=TA_CENTER, textColor=colors.white)
MONTH_OFF = _style('PassportMonthOff', fontSize=8, leading=9, alignment=TA_CENTER, textColor=MUTED)
QR_CAPTION = _style('PassportQRCaption', fontSize=8, leading=10, alignment=TA_CENTER, textColor=INK)
QR_LINK = _style('PassportQRLink', fontSize=8, leading=10, alignment=TA_CENTER, textColor=GREEN_800)


class QRFlowable(Flowable):
    def __init__(self, value, size=64):
        super().__init__()
        self.value = value
        self.width = size
        self.height = size

    def draw(self):
        drawing = Drawing(self.width, self.height)
        drawing.add(qr.QrCodeWidget(self.value, barWidth=self.width, barHeight=self.height,
                                    barLevel='M', barBorder=2))
        renderPDF.draw(drawing, self.canv, 0, 0)


class CostProfitBar(Flowable):
    def __init__(self, cost, profit, width=CONTENT_WIDTH):
        super().__init__()
        self.cost = cost
        self.profit = profit
        self.width = width
        self.height = 8

    def draw(self):
        cost = self.cost if isinstance(self.cost, (int, float)) else 0
        profit = self.profit if isinstance(self.profit, (int, float)) else 0
        total = cost + profit
        cost_share = cost / total if cost >= 0 and profit >= 0 and total > 0 else 1
        cost_width = self.width * max(0, min(1, cost_share))
        self.canv.setFillColor(colors.HexColor('#E5EEE3'))
        self.canv.rect(0, 0, self.width, self.height, fill=1, stroke=0)
        self.canv.setFillColor(GREEN_700)
        self.canv.rect(0, 0, cost_width, self.height, fill=1, stroke=0)
        if cost_width < self.width:
            self.canv.setFillColor(colors.HexColor('#7AC768'))
            self.canv.rect(cost_width, 0, self.width - cost_width, self.height, fill=1, stroke=0)


def _text(value):
    return '—' if value is None or value == '' else str(value)


def _p(value, style=BODY):
    return Paragraph(escape(_text(value)).replace('\n', '<br/>'), style)


def _label(label, value, style=BODY):
    return Paragraph(f'<b>{escape(str(label))}:</b> {escape(_text(value))}', style)


def _number(value, digits=2):
    if value is None or value == '':
        return '—'
    text = f'{value:,.{digits}f}'
    if digits:
        text = text.rstrip('0').rstrip('.')
    return text


def _measure(value, unit, digits=2):
    number = _number(value, digits)
    return '—' if number == '—' else f'{number} {unit}'


def _money(value, currency):
    if value is None or value == '':
        return '—'
    return f'{value:,.0f} {currency or ""}'.strip()


def _section(title, badge=None):
    table = Table([[_p(title, SECTION), _p(badge or '', BADGE)]],
                  colWidths=[CONTENT_WIDTH * 0.72, CONTENT_WIDTH * 0.28])
    table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
        ('LINEBELOW', (0, 0), (-1, -1), 0.6, HAIR),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    return [table, Spacer(1, 5)]


def _month_strip(value):
    rainy_text = (value or '').lower()
    rainy_all = 'all' in rainy_text
    cells = []
    commands = []
    for index, month in enumerate(MONTHS):
        rainy = rainy_all or month.lower() in rainy_text
        cells.append(_p(month, MONTH_ON if rainy else MONTH_OFF))
        commands.append(('BACKGROUND', (index, 0), (index, 0), GREEN_700 if rainy else GREEN_50))
    table = Table([cells], colWidths=[CONTENT_WIDTH / 12] * 12, rowHeights=[16])
    commands.extend([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 1),
        ('RIGHTPADDING', (0, 0), (-1, -1), 1),
        ('TOPPADDING', (0, 0), (-1, -1), 1),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
        ('BOX', (0, 0), (-1, -1), 0.4, HAIR),
    ])
    table.setStyle(TableStyle(commands))
    return table


def build_passport_pdf(plot, soil, assessment, enterprise=None, climate=None, app_url=None):
    app_url = (app_url or 'http://localhost:5000/').rstrip('/') + '/'
    generated = utcnow().strftime('%Y-%m-%d %H:%M')
    method = assessment.method if assessment and assessment.method else 'FAO Land Qualities'
    location = ' '.join(x for x in (plot.subregion, plot.region, plot.country) if x) or '—'
    quality = soil.quality_status if soil and soil.quality_status else 'No data'
    mode = getattr(soil, 'measurement_mode', None) if soil else None
    mode = mode or 'Manual'
    story = []

    if soil and soil.quality_status == 'Validated':
        stamp_text = 'VERIFIED'
        stamp_color = GREEN_800
        stamp_bg = GREEN_100
        stamp_note = 'Verified by the system: calibrated SoilScan, plausible values, taken at the planned point.'
    elif soil:
        stamp_text = 'PROVISIONAL'
        stamp_color = AMBER
        stamp_bg = AMBER_BG
        stamp_note = 'This reading has not been verified. Confirm before investing.'
    else:
        stamp_text = 'NO DATA YET'
        stamp_color = MUTED
        stamp_bg = colors.white
        stamp_note = 'No soil data is available for this parcel yet.'
    stamp_style = ParagraphStyle(
        'PassportStamp', parent=BODY, fontName='Helvetica-Bold', fontSize=10, leading=12,
        alignment=TA_CENTER, textColor=stamp_color, borderColor=stamp_color, borderWidth=1.5,
        borderPadding=6, backColor=stamp_bg,
    )
    identity_left = [
        _p(plot.name, PARCEL), Spacer(1, 4),
        _label('Owner', plot.owner_name), _label('Location', location),
        _label('Area', _measure(plot.area_ha, 'ha', 4)),
        _label('Perimeter', _measure(plot.perimeter_m, 'm', 1)),
    ]
    identity_right = [_p(stamp_text, stamp_style), Spacer(1, 4), _p(stamp_note, RIGHT_SMALL)]
    identity = Table([[identity_left, identity_right]], colWidths=[CONTENT_WIDTH - 155, 155])
    identity.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BACKGROUND', (0, 0), (-1, -1), GREEN_50),
        ('BOX', (0, 0), (-1, -1), 0.6, HAIR),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.extend([identity, Spacer(1, 8)])

    story.extend(_section('Soil (latest usable reading)', f'Quality: {quality} - {mode}'))
    soil_cells = []
    for label, key, unit in [
        ('pH', 'ph', ''), ('Nitrogen (N)', 'nitrogen', ''), ('Phosphorus (P)', 'phosphorus', ''),
        ('Potassium (K)', 'potassium', ''), ('Moisture', 'moisture', '%'),
    ]:
        value = _text(getattr(soil, key)) if soil else '—'
        if unit and value != '—':
            value = f'{value}{unit}'
        soil_cells.append([_p(label, SOIL_LABEL), _p(value, SOIL_VALUE)])
    soil_table = Table([soil_cells], colWidths=[CONTENT_WIDTH / 5] * 5)
    soil_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BACKGROUND', (0, 0), (-1, -1), GREEN_50),
        ('GRID', (0, 0), (-1, -1), 0.5, HAIR),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(soil_table)
    story.append(Spacer(1, 4))
    area_m2 = plot.area_ha * 10000 if plot.area_ha is not None else None
    soil_meta = Table([
        [_label('Texture', soil.texture if soil else '—', SMALL),
         _label('Drainage', soil.drainage if soil else '—', SMALL)],
        [_label('Source', soil.source if soil else '—', SMALL),
         _label('Approx. area', _measure(area_m2, 'm²', 0), SMALL)],
    ], colWidths=[CONTENT_WIDTH / 2] * 2)
    soil_meta.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(soil_meta)
    if soil and soil.quality_status != 'Validated':
        story.append(Spacer(1, 3))
        story.append(_p('This reading has not been verified. Confirm before investing.', SMALL))
    elif not soil:
        story.append(_p('No soil reading yet.', BODY))
    story.append(Spacer(1, 6))

    if assessment:
        crop = _text(assessment.crop)
        class_name = _text(assessment.suitability_class)
        story.extend(_section('Suitability & Investment Assessment', f'Crop: {crop} - Class: {class_name}'))
        class_description = CLASS_TEXT.get(class_name, 'Suitability result')
        left = [
            _p(class_name, GRADE), _p(f'{crop} - {class_description}', CENTER_BODY),
            _p(f'Score: {_number(assessment.score, 1)} / 100', CENTER_SMALL),
            _p('No major quality limitations detected.' if class_name == 'S1'
               else 'Review the recommendations below.', CENTER_SMALL),
        ]
        currency = assessment.currency or ''
        finance_width = CONTENT_WIDTH * 0.68 - 16
        finance = Table([
            [_p('Investment', LABEL), _p('Revenue', LABEL)],
            [_p(_money(assessment.total_investment, currency), METRIC),
             _p(_money(assessment.projected_revenue, currency), METRIC)],
            [_p('Net profit', LABEL), _p('ROI', LABEL)],
            [_p(_money(assessment.net_profit, currency), METRIC),
             _p(_measure(assessment.roi_percent, '%', 1), METRIC)],
        ], colWidths=[finance_width / 2] * 2)
        finance.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('BACKGROUND', (0, 0), (-1, -1), GREEN_50),
            ('GRID', (0, 0), (-1, -1), 0.4, HAIR),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        payback = _measure(assessment.payback_years, 'years', 1)
        right = [finance, Spacer(1, 4), _p(f'Payback: {payback} | Currency: {currency or "—"}', SMALL)]
        assessment_table = Table([[left, right]], colWidths=[CONTENT_WIDTH * 0.32, CONTENT_WIDTH * 0.68])
        assessment_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (0, 0), (0, 0), GREEN_100),
            ('BOX', (0, 0), (0, 0), 0.6, HAIR),
            ('BOX', (1, 0), (1, 0), 0.6, HAIR),
            ('LEFTPADDING', (0, 0), (-1, -1), 8),
            ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ]))
        story.extend([assessment_table, Spacer(1, 4), CostProfitBar(assessment.total_investment,
                                                                     assessment.net_profit), Spacer(1, 3)])
        cost_text = _money(assessment.total_investment, currency)
        profit_text = _money(assessment.net_profit, currency)
        story.append(_p(f'Cost: {cost_text} | Net profit: {profit_text}', SMALL))
        if assessment.recommendations:
            story.append(Spacer(1, 4))
            story.append(_p('Recommendations', SECTION_SMALL))
            for part in str(assessment.recommendations)[:1200].split(';'):
                if part.strip():
                    story.append(_p(f'- {part.strip()}', BODY))
    else:
        story.extend(_section('Suitability & Investment Assessment', 'No assessment'))
        story.append(_p('No assessment yet.', BODY))
    story.append(Spacer(1, 6))

    story.extend(_section('Climate & Enterprise Plan'))
    climate_width = CONTENT_WIDTH * 0.55
    enterprise_width = CONTENT_WIDTH - climate_width
    if climate is not None and (climate.avg_annual_rainfall_mm is not None or climate.avg_temp_c is not None):
        rainfall = _measure(climate.avg_annual_rainfall_mm, 'mm/yr', 0)
        temperature = _measure(climate.avg_temp_c, '°C', 1)
        dry_spell = _measure(climate.dry_season_months, 'months', 0)
        climate_content = [
            _label('Rainfall', rainfall), _label('Average temperature', temperature),
            _label('Longest dry spell', dry_spell),
        ]
    else:
        climate_content = [_p('Not available', BODY)]
    if enterprise:
        enterprise_content = [
            _p(enterprise.enterprise_name, ENTERPRISE_NAME),
            _p(f'{enterprise.enterprise_type} - {enterprise.production_system}', SMALL),
            _label('Feasibility', _number(enterprise.feasibility_score, 0), SMALL),
        ]
    else:
        enterprise_content = [
            _p('No enterprise plan yet', VALUE),
            _p('Complete Step 5 (Enterprise) in AGRILAND to add production system, inputs, labour, and infrastructure requirements.',
               SMALL),
        ]
    climate_enterprise = Table([[climate_content, enterprise_content]], colWidths=[climate_width, enterprise_width])
    climate_enterprise.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BACKGROUND', (0, 0), (0, 0), GREEN_50),
        ('BOX', (0, 0), (0, 0), 0.6, HAIR),
        ('BOX', (1, 0), (1, 0), 0.6, HAIR),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(climate_enterprise)
    if climate is not None and (climate.avg_annual_rainfall_mm is not None or climate.avg_temp_c is not None):
        story.append(Spacer(1, 4))
        if climate.rainy_season_months:
            story.append(_label('Rainy months (50 mm or more)', climate.rainy_season_months, SMALL))
            story.append(Spacer(1, 3))
            story.append(_month_strip(climate.rainy_season_months))
        story.append(Spacer(1, 3))
        story.append(_label('Source', climate.source, SMALL))
        if climate.source and climate.source.startswith('NASA POWER'):
            story.append(_p('Regional long-term average for a grid of about 55 km, not measured on this parcel.', SMALL))
    if enterprise:
        story.append(Spacer(1, 4))
        for label, value in [
            ('Inputs', enterprise.input_requirements), ('Labour', enterprise.labour_requirements),
            ('Infrastructure', enterprise.infrastructure_requirements), ('Notes', enterprise.notes),
        ]:
            if value:
                story.append(_label(label, value, SMALL))
    story.append(Spacer(1, 8))

    bottom_left = [
        _label('Method', method, SMALL), Spacer(1, 3), _p(DISCLAIMER, SMALL),
        Spacer(1, 3), _p('Smart Farming for a Prosperous Uganda', SMALL),
    ]
    bottom_right = [
        QRFlowable(app_url), Spacer(1, 3), _p('Scan to open the AGRILAND app', QR_CAPTION),
        Paragraph(f'<link href={quoteattr(app_url)}>{escape(app_url)}</link>', QR_LINK),
    ]
    bottom = Table([[bottom_left, bottom_right]], colWidths=[CONTENT_WIDTH - 160, 160])
    bottom.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LINEABOVE', (0, 0), (-1, -1), 0.8, HAIR),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(bottom)

    def draw_page(canvas, doc):
        canvas.saveState()
        canvas.setTitle(f'AGRILAND Land Investment Passport - {plot.name}')
        canvas.setAuthor('AGRILAND')
        canvas.setSubject('Land investment decision-support summary')
        canvas.setKeywords('AGRILAND, land passport, agricultural decision support')
        canvas.setCreator('AGRILAND')
        canvas.setViewerPreference('DisplayDocTitle', 'true')
        canvas.setFillColor(colors.HexColor('#E6F4E4'))
        canvas.setFont('Helvetica-Bold', 42)
        canvas.translate(PAGE_WIDTH / 2, PAGE_HEIGHT / 2)
        canvas.rotate(35)
        canvas.drawCentredString(0, 0, 'AGRILAND')
        canvas.restoreState()

        canvas.saveState()
        canvas.setFillColor(GREEN_950)
        canvas.rect(0, PAGE_HEIGHT - 64, PAGE_WIDTH, 64, fill=1, stroke=0)
        canvas.setFillColor(colors.white)
        canvas.setFont('Helvetica-Bold', 17)
        canvas.drawString(36, PAGE_HEIGHT - 28, 'AGRILAND')
        canvas.setFont('Helvetica', 9)
        canvas.drawString(36, PAGE_HEIGHT - 44, 'Land Investment Passport')
        canvas.setFont('Helvetica-Bold', 8)
        canvas.drawRightString(PAGE_WIDTH - 36, PAGE_HEIGHT - 22, 'OFFICIAL SUMMARY')
        canvas.setFont('Helvetica', 8)
        canvas.drawRightString(PAGE_WIDTH - 36, PAGE_HEIGHT - 36, f'Generated: {generated} UTC')
        canvas.drawRightString(PAGE_WIDTH - 36, PAGE_HEIGHT - 49, f'Method: {method}')
        canvas.setFillColor(GOLD)
        canvas.rect(0, PAGE_HEIGHT - 68, PAGE_WIDTH, 4, fill=1, stroke=0)
        canvas.setStrokeColor(HAIR)
        canvas.line(36, 30, PAGE_WIDTH - 36, 30)
        canvas.setFillColor(MUTED)
        canvas.setFont('Helvetica', 8)
        canvas.drawString(36, 18, 'AGRILAND - indicative decision support only')
        canvas.drawRightString(PAGE_WIDTH - 36, 18, f'Page {doc.page}')
        canvas.restoreState()

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=88, bottomMargin=42,
        pageCompression=0,
    )
    doc.build(story, onFirstPage=draw_page, onLaterPages=draw_page)
    buf.seek(0)
    return buf
