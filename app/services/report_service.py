"""Branded Land Investment Passport PDF."""
import json
import math
from io import BytesIO
from xml.sax.saxutils import escape, quoteattr

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from PIL import Image as PILImage, ImageOps

from app.utils import utcnow

DISCLAIMER = 'Indicative decision support only. Confirm before investing.'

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
RED = colors.HexColor('#A12727')
RED_BG = colors.HexColor('#FDECEC')
GOLD = colors.HexColor('#D8C04A')
PAGE_WIDTH, PAGE_HEIGHT = A4
CONTENT_WIDTH = PAGE_WIDTH - 72
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def _style(name, **kwargs):
    options = dict(fontName='Helvetica', fontSize=9, leading=12, textColor=INK)
    options.update(kwargs)
    return ParagraphStyle(name, **options)


BODY = _style('PassportBody')
SMALL = _style('PassportSmall', fontSize=8, leading=10, textColor=MUTED)
VALUE = _style('PassportValue', fontName='Helvetica-Bold', fontSize=9, leading=11)
SECTION = _style('PassportSection', fontName='Helvetica-Bold', fontSize=11, leading=14,
                 textColor=GREEN_950, spaceAfter=3)
SECTION_SMALL = _style('PassportSectionSmall', fontName='Helvetica-Bold', fontSize=9, leading=11,
                       textColor=GREEN_950, spaceAfter=2)
BADGE = _style('PassportBadge', fontSize=8, leading=10, textColor=GREEN_800, alignment=TA_RIGHT)
PARCEL = _style('PassportParcel', fontName='Helvetica-Bold', fontSize=20, leading=22)
SOIL_LABEL = _style('PassportSoilLabel', fontSize=8, leading=10, textColor=MUTED)
SOIL_VALUE = _style('PassportSoilValue', fontName='Courier-Bold', fontSize=12, leading=14)
SOIL_NOTE = _style('PassportSoilNote', fontSize=7, leading=8, textColor=GREEN_800)
SOIL_NOTE_FLAG = _style('PassportSoilNoteFlag', fontSize=7, leading=8, textColor=AMBER)
ENTERPRISE_NAME = _style('PassportEnterpriseName', fontName='Helvetica-Bold', fontSize=11, leading=13,
                         textColor=GREEN_950)
MONTH_ON = _style('PassportMonthOn', fontSize=8, leading=9, alignment=TA_CENTER, textColor=colors.white)
MONTH_OFF = _style('PassportMonthOff', fontSize=8, leading=9, alignment=TA_CENTER, textColor=MUTED)
TABLE_HEAD = _style('PassportTableHead', fontName='Helvetica-Bold', fontSize=8, leading=10,
                    alignment=TA_CENTER, textColor=colors.white)
TABLE_CELL = _style('PassportTableCell', fontSize=8, leading=10)
TABLE_CELL_CENTER = _style('PassportTableCellCenter', fontSize=8, leading=10, alignment=TA_CENTER)
SUITABLE = _style('PassportSuitable', fontName='Helvetica-Bold', fontSize=8, leading=10,
                  alignment=TA_CENTER, textColor=GREEN_800)
MARGINAL = _style('PassportMarginal', fontName='Helvetica-Bold', fontSize=8, leading=10,
                  alignment=TA_CENTER, textColor=AMBER)
NOT_SUITABLE = _style('PassportNotSuitable', fontName='Helvetica-Bold', fontSize=8, leading=10,
                      alignment=TA_CENTER, textColor=RED)
QR_CAPTION = _style('PassportQRCaption', fontSize=8, leading=10, alignment=TA_CENTER, textColor=INK)
QR_LINK = _style('PassportQRLink', fontSize=8, leading=10, alignment=TA_CENTER, textColor=GREEN_800)


def _numeric(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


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


def _report_number(plot):
    try:
        return f'ALP-{int(getattr(plot, "id", None)):05d}'
    except (TypeError, ValueError):
        return 'ALP------'


def _draw_path(canvas, commands, fill=None, stroke=None, line_width=1):
    path = canvas.beginPath()
    for command in commands:
        operation = command[0]
        if operation == 'M':
            path.moveTo(*command[1:])
        elif operation == 'L':
            path.lineTo(*command[1:])
        elif operation == 'C':
            path.curveTo(*command[1:])
        elif operation == 'Z':
            path.close()
    canvas.setLineWidth(line_width)
    if fill is not None:
        canvas.setFillColor(fill)
    if stroke is not None:
        canvas.setStrokeColor(stroke)
    canvas.drawPath(path, fill=1 if fill is not None else 0, stroke=1 if stroke is not None else 0)


def draw_agriland_logo(canvas, x, y, width, height, on_dark=False):
    ring = colors.white if on_dark else GREEN_800
    leaf = colors.HexColor('#8fe08a') if on_dark else colors.HexColor('#2e9d46')
    field = colors.HexColor('#4fbf5a') if on_dark else colors.HexColor('#1f8a3a')
    field2 = colors.HexColor('#a6e87a') if on_dark else colors.HexColor('#6cc04a')
    canvas.saveState()
    canvas.translate(x, y)
    canvas.scale(width / 64, height / 72)
    canvas.translate(0, 72)
    canvas.scale(1, -1)
    canvas.setLineJoin(1)
    _draw_path(canvas, [
        ('M', 32, 3), ('C', 18, 3, 7, 13.5, 7, 26.5),
        ('C', 7, 41, 22, 55, 32, 62), ('C', 42, 55, 57, 41, 57, 26.5),
        ('C', 57, 13.5, 46, 3, 32, 3), ('Z',),
    ], stroke=ring, line_width=5.5)
    canvas.setStrokeColor(leaf)
    canvas.setLineWidth(3.5)
    canvas.line(32, 36, 32, 23)
    _draw_path(canvas, [
        ('M', 32, 25), ('C', 32, 17, 26, 13, 19.5, 13.5),
        ('C', 19.5, 20, 24, 25, 32, 25), ('Z',),
    ], fill=leaf)
    _draw_path(canvas, [
        ('M', 32, 23), ('C', 32, 15, 38, 11, 44.5, 11.5),
        ('C', 44.5, 18, 40, 23, 32, 23), ('Z',),
    ], fill=leaf)
    _draw_path(canvas, [
        ('M', 3, 55), ('C', 16, 49, 30, 51, 42, 58),
        ('C', 50, 62, 57, 62, 62, 60), ('C', 52, 69, 30, 72, 3, 55), ('Z',),
    ], fill=field)
    _draw_path(canvas, [
        ('M', 10, 61), ('C', 22, 57, 34, 59, 44, 65),
        ('C', 36, 70, 22, 70, 10, 61), ('Z',),
    ], fill=field2)
    canvas.restoreState()


def draw_qr_stamp(canvas, x, y, width=110, height=54):
    canvas.saveState()
    canvas.translate(x + width / 2, y + height / 2)
    canvas.rotate(-3)
    canvas.translate(-width / 2, -height / 2)
    canvas.setStrokeColor(colors.white)
    canvas.setFillColor(colors.white)
    canvas.setLineWidth(1.1)
    canvas.rect(0, 0, width, height, stroke=1, fill=0)
    finder_size = height * 0.18

    def finder(fx, fy):
        canvas.rect(fx, fy, finder_size, finder_size, stroke=1, fill=0)
        canvas.rect(fx + finder_size * 0.28, fy + finder_size * 0.28,
                    finder_size * 0.44, finder_size * 0.44, stroke=0, fill=1)

    finder(width * 0.04, height * 0.06)
    finder(width * 0.78, height * 0.06)
    finder(width * 0.04, height * 0.76)
    modules = [
        (0.30, 0.08, 0.06, 0.04), (0.40, 0.08, 0.04, 0.04),
        (0.55, 0.08, 0.08, 0.04), (0.68, 0.08, 0.04, 0.04),
        (0.28, 0.18, 0.04, 0.05), (0.36, 0.18, 0.08, 0.04),
        (0.62, 0.18, 0.04, 0.05), (0.72, 0.18, 0.06, 0.04),
        (0.28, 0.72, 0.05, 0.04), (0.40, 0.72, 0.08, 0.04),
        (0.58, 0.72, 0.04, 0.04), (0.68, 0.72, 0.06, 0.04),
        (0.30, 0.84, 0.04, 0.04), (0.48, 0.84, 0.06, 0.04),
        (0.62, 0.84, 0.04, 0.04), (0.28, 0.28, 0.04, 0.04),
        (0.70, 0.28, 0.04, 0.04), (0.28, 0.62, 0.04, 0.04),
        (0.70, 0.62, 0.04, 0.04),
    ]
    for rx, ry, rw, rh in modules:
        canvas.rect(rx * width, ry * height, rw * width, rh * height, stroke=0, fill=1)
    canvas.setFont('Helvetica-Bold', max(6, height * 0.15))
    canvas.drawCentredString(width / 2, height * 0.56, 'AGRILAND')
    canvas.setFont('Helvetica', max(4, height * 0.09))
    canvas.drawCentredString(width / 2, height * 0.43, 'LAND PASSPORT')
    canvas.setLineWidth(0.6)
    canvas.line(width * 0.25, height * 0.34, width * 0.75, height * 0.34)
    canvas.line(width * 0.25, height * 0.30, width * 0.75, height * 0.30)
    canvas.restoreState()


def draw_assessment_stamp(canvas, center_x, center_y, radius=25):
    canvas.saveState()
    canvas.setFillColor(colors.Color(1, 1, 1, alpha=0.88))
    canvas.circle(center_x, center_y, radius, fill=1, stroke=0)
    canvas.setStrokeColor(GREEN_800)
    canvas.setLineWidth(1.4)
    canvas.circle(center_x, center_y, radius, fill=0, stroke=1)
    canvas.setLineWidth(0.6)
    canvas.circle(center_x, center_y, radius - 3, fill=0, stroke=1)
    canvas.setFillColor(GREEN_800)
    canvas.setFont('Helvetica-Bold', 7)
    canvas.drawCentredString(center_x, center_y + 5, 'AGRILAND')
    canvas.setFont('Helvetica-Bold', 5.2)
    canvas.drawCentredString(center_x, center_y - 3, 'LAND ASSESSMENT')
    canvas.setFont('Helvetica', 4.8)
    canvas.drawCentredString(center_x, center_y - 10, 'PASSPORT')
    canvas.restoreState()


class ParcelPhotoFlowable(Flowable):
    def __init__(self, photo_bytes, report_number, area_text, width=CONTENT_WIDTH):
        super().__init__()
        self.width = width
        self.height = 154
        self.report_number = report_number
        self.area_text = area_text
        self.reader = None
        self.pixel_width = 1
        self.pixel_height = 1
        if photo_bytes:
            try:
                with PILImage.open(BytesIO(photo_bytes)) as source:
                    image = ImageOps.exif_transpose(source)
                    image.thumbnail((1400, 900))
                    if image.mode not in ('RGB', 'L'):
                        image = image.convert('RGB')
                    output = BytesIO()
                    image.save(output, format='JPEG', quality=85, optimize=True)
                    output.seek(0)
                    self.reader = ImageReader(output)
                    self.pixel_width, self.pixel_height = image.size
            except Exception:
                self.reader = None

    def draw(self):
        canvas = self.canv
        canvas.setFillColor(GREEN_50)
        canvas.roundRect(0, 0, self.width, self.height, 6, fill=1, stroke=0)
        canvas.setStrokeColor(HAIR)
        canvas.roundRect(0, 0, self.width, self.height, 6, fill=0, stroke=1)
        image_box_height = 116
        if self.reader is not None:
            scale = min((self.width - 16) / self.pixel_width, image_box_height / self.pixel_height)
            image_width = self.pixel_width * scale
            image_height = self.pixel_height * scale
            image_x = 8 + (self.width - 16 - image_width) / 2
            image_y = 30 + (image_box_height - image_height) / 2
            canvas.drawImage(self.reader, image_x, image_y, image_width, image_height)
            canvas.setFillColor(colors.Color(0, 0, 0, alpha=0.65))
            canvas.rect(image_x, image_y, image_width, 14, fill=1, stroke=0)
            canvas.setFillColor(colors.white)
            canvas.setFont('Helvetica-Bold', 6.5)
            canvas.drawString(image_x + 5, image_y + 4, f'{self.report_number} | {self.area_text}')
            stamp_x = min(image_x + image_width - 27, self.width - 33)
            stamp_y = image_y + image_height - 27
            draw_assessment_stamp(canvas, stamp_x, stamp_y)
        else:
            canvas.setFillColor(MUTED)
            canvas.setFont('Helvetica', 9)
            canvas.drawCentredString(self.width / 2, 82, 'Parcel photo unavailable')
        canvas.setFillColor(INK)
        canvas.setFont('Helvetica-Bold', 8)
        canvas.drawString(8, 15, f'Report no. {self.report_number}   |   Area {self.area_text}')
        canvas.setFillColor(MUTED)
        canvas.setFont('Helvetica', 6.5)
        canvas.drawRightString(self.width - 8, 15, 'Owner-uploaded parcel photo')


class RoiChartFlowable(Flowable):
    def __init__(self, assessments, width=CONTENT_WIDTH):
        super().__init__()
        self.rows = []
        for row in assessments:
            value = _numeric(getattr(row, 'roi_percent', None))
            if value is None:
                continue
            self.rows.append((str(getattr(row, 'crop', '—')), value))
        self.width = width
        self.height = 30 + len(self.rows) * 18 if self.rows else 30

    def draw(self):
        canvas = self.canv
        canvas.setFillColor(GREEN_50)
        canvas.roundRect(0, 0, self.width, self.height, 6, fill=1, stroke=0)
        canvas.setFillColor(INK)
        canvas.setFont('Helvetica-Bold', 8)
        canvas.drawString(8, self.height - 12, 'Projected ROI comparison')
        if not self.rows:
            canvas.setFont('Helvetica', 7)
            canvas.drawString(8, 10, 'ROI not available')
            return
        label_width = 95
        chart_left = label_width
        chart_right = self.width - 45
        zero = (chart_left + chart_right) / 2
        max_value = max(10, max(abs(value) for _, value in self.rows) * 1.1)
        scale = (chart_right - chart_left) / (2 * max_value)
        canvas.setStrokeColor(HAIR)
        canvas.setLineWidth(0.5)
        for tick in (-max_value, max_value):
            x = zero + tick * scale
            canvas.line(x, 18, x, self.height - 20)
        canvas.setStrokeColor(INK)
        canvas.line(zero, 18, zero, self.height - 20)
        for index, (crop, value) in enumerate(self.rows):
            y = self.height - 30 - index * 18
            canvas.setFillColor(INK)
            canvas.setFont('Helvetica', 7)
            canvas.drawRightString(label_width - 5, y + 2, crop)
            if value >= 0:
                canvas.setFillColor(GREEN_700)
                canvas.rect(zero, y, max(1, value * scale), 9, fill=1, stroke=0)
                canvas.setFillColor(GREEN_800)
            else:
                canvas.setFillColor(RED)
                canvas.rect(zero + value * scale, y, max(1, -value * scale), 9, fill=1, stroke=0)
                canvas.setFillColor(RED)
            canvas.setFont('Helvetica', 7)
            canvas.drawRightString(self.width - 5, y + 2, f'{value:+.1f}%')
        canvas.setFillColor(MUTED)
        canvas.setFont('Helvetica', 6)
        canvas.drawCentredString(zero, 6, '0%')


class FeasibilityBarFlowable(Flowable):
    def __init__(self, score, width=180):
        super().__init__()
        self.score = score
        self.width = width
        self.height = 8

    def draw(self):
        canvas = self.canv
        canvas.setFillColor(colors.HexColor('#EFE7D8'))
        canvas.roundRect(0, 0, self.width, self.height, 4, fill=1, stroke=0)
        if self.score is not None:
            share = max(0, min(100, self.score)) / 100
            canvas.setFillColor(AMBER if self.score < 50 else GREEN_700)
            canvas.rect(0, 0, max(1, self.width * share), self.height, fill=1, stroke=0)


class QRFlowable(Flowable):
    def __init__(self, value, size=80, branded=True):
        super().__init__()
        self.value = value
        self.width = size
        self.height = size
        self.branded = branded

    def draw(self):
        drawing = Drawing(self.width, self.height)
        drawing.add(qr.QrCodeWidget(self.value, barWidth=self.width, barHeight=self.height,
                                    barLevel='H', barBorder=2))
        renderPDF.draw(drawing, self.canv, 0, 0)
        if self.branded:
            badge = self.width * 0.24
            x = (self.width - badge) / 2
            y = (self.height - badge) / 2
            self.canv.setFillColor(colors.white)
            self.canv.roundRect(x, y, badge, badge, 3, fill=1, stroke=0)
            self.canv.setStrokeColor(GREEN_800)
            self.canv.setLineWidth(0.6)
            self.canv.roundRect(x, y, badge, badge, 3, fill=0, stroke=1)
            draw_agriland_logo(self.canv, x + badge * 0.18, y + badge * 0.12,
                               badge * 0.64, badge * 0.72)


def _geometry_rings(plot):
    raw = getattr(plot, 'geometry', None)
    if isinstance(raw, str):
        try:
            geometry = json.loads(raw)
        except (TypeError, ValueError):
            return []
    elif isinstance(raw, dict):
        geometry = raw
    else:
        return []
    if not isinstance(geometry, dict):
        return []
    if geometry.get('type') == 'Polygon':
        polygons = [geometry.get('coordinates') or []]
    elif geometry.get('type') == 'MultiPolygon':
        polygons = geometry.get('coordinates') or []
    else:
        return []
    if not isinstance(polygons, list):
        return []
    rings = []
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon or not isinstance(polygon[0], list):
            continue
        ring = []
        for point in polygon[0]:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                continue
            lng = _numeric(point[0])
            lat = _numeric(point[1])
            if lng is not None and lat is not None:
                ring.append((lng, lat))
        if len(ring) >= 3:
            rings.append(ring)
    return rings


def _plot_coordinates(plot):
    lat = _numeric(getattr(plot, 'center_lat', None))
    lng = _numeric(getattr(plot, 'center_lng', None))
    if lat is not None and lng is not None:
        return lat, lng
    rings = _geometry_rings(plot)
    if rings:
        points = rings[0]
        return (sum(point[1] for point in points) / len(points),
                sum(point[0] for point in points) / len(points))
    return None, None


class ParcelMapFlowable(Flowable):
    def __init__(self, plot, width=149, height=56):
        super().__init__()
        self.plot = plot
        self.width = width
        self.height = height
        self.rings = _geometry_rings(plot)

    def draw(self):
        canvas = self.canv
        canvas.setFillColor(GREEN_50)
        canvas.roundRect(0, 0, self.width, self.height, 5, fill=1, stroke=0)
        canvas.setStrokeColor(HAIR)
        canvas.setLineWidth(0.5)
        canvas.roundRect(0, 0, self.width, self.height, 5, fill=0, stroke=1)
        if not self.rings:
            canvas.setFillColor(MUTED)
            canvas.setFont('Helvetica', 7)
            canvas.drawCentredString(self.width / 2, self.height / 2, 'Map not available')
            return
        canvas.setStrokeColor(HAIR)
        canvas.setLineWidth(0.25)
        for index in range(1, 4):
            x = self.width * index / 4
            y = self.height * index / 4
            canvas.line(x, 4, x, self.height - 4)
            canvas.line(4, y, self.width - 4, y)
        points = [point for ring in self.rings for point in ring]
        cos_lat = math.cos(math.radians(sum(point[1] for point in points) / len(points)))
        projected = [(lng * cos_lat, lat) for lng, lat in points]
        min_x = min(point[0] for point in projected)
        max_x = max(point[0] for point in projected)
        min_y = min(point[1] for point in projected)
        max_y = max(point[1] for point in projected)
        span_x = max(max_x - min_x, 1e-9)
        span_y = max(max_y - min_y, 1e-9)
        scale = min((self.width - 12) / span_x, (self.height - 12) / span_y)
        x_offset = (self.width - span_x * scale) / 2 - min_x * scale
        y_offset = (self.height - span_y * scale) / 2 - min_y * scale

        def project(lng, lat):
            return lng * cos_lat * scale + x_offset, lat * scale + y_offset

        for ring in self.rings:
            path = canvas.beginPath()
            for index, (lng, lat) in enumerate(ring):
                x, y = project(lng, lat)
                if index == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            path.close()
            canvas.setFillColor(GREEN_100)
            canvas.setStrokeColor(GREEN_700)
            canvas.setLineWidth(1)
            canvas.drawPath(path, fill=1, stroke=1)
        lat, lng = _plot_coordinates(self.plot)
        if lat is not None and lng is not None:
            x, y = project(lng, lat)
            x = max(4, min(self.width - 4, x))
            y = max(4, min(self.height - 4, y))
            canvas.setFillColor(RED)
            canvas.circle(x, y, 2, fill=1, stroke=0)
            canvas.setFillColor(INK)
            canvas.setFont('Helvetica', 5)
            canvas.drawString(x + 3, y + 3, 'Center')
        canvas.setFillColor(MUTED)
        canvas.setFont('Helvetica', 5)
        canvas.drawRightString(self.width - 4, self.height - 8, 'N')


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


def _assessment_limiting_details(row):
    try:
        report = json.loads(getattr(row, 'report_json', '') or '{}')
    except (TypeError, ValueError):
        report = {}
    if not isinstance(report, dict):
        report = {}
    suitability = report.get('suitability') or {}
    if not isinstance(suitability, dict):
        suitability = {}
    qualities = suitability.get('qualities')
    if not isinstance(qualities, dict) or not qualities:
        try:
            qualities = json.loads(getattr(row, 'limiting_qualities', '') or '{}')
        except (TypeError, ValueError):
            qualities = {}
    if not isinstance(qualities, dict):
        qualities = {}
    return suitability, qualities


def _limiting_factor(row):
    suitability, qualities = _assessment_limiting_details(row)
    key = suitability.get('most_limiting')
    if not key:
        limiting = [(name, detail) for name, detail in qualities.items()
                    if isinstance(detail, dict) and detail.get('limiting')]
        if limiting:
            key = max(limiting, key=lambda item: item[1].get('rating') or 0)[0]
    if not key:
        return 'No major limiting factor'
    detail = qualities.get(key) or {}
    label = str(key).replace('_', ' ').capitalize()
    note = detail.get('note') if isinstance(detail, dict) else None
    return f'{label}: {note}' if note else label


def _soil_note(key, value):
    number = _numeric(value)
    if number is None:
        return 'Not recorded', True
    if key == 'ph':
        if 5.5 <= number <= 7.0:
            return 'Optimal (5.5-7.0)', False
        if 5.0 <= number < 5.5 or 7.0 < number <= 7.5:
            return 'Moderate', False
        return 'Limiting', True
    if key == 'moisture':
        if number >= 20:
            return 'Good (>=20%)', False
        if number >= 15:
            return 'Moderate (15-19%)', False
        if number >= 10:
            return 'Marginal (10-14%)', True
        return 'Low (<10%)', True
    thresholds = {
        'nitrogen': (25, 15, 'Good (>=25)', 'Moderate (15-24)', 'Low (<15)'),
        'phosphorus': (20, 12, 'High (>=20)', 'Moderate (12-19)', 'Low (<12)'),
        'potassium': (100, 70, 'Good (>=100)', 'Moderate (70-99)', 'Low (<70)'),
    }
    high, moderate, high_label, moderate_label, low_label = thresholds[key]
    if number >= high:
        return high_label, False
    if number >= moderate:
        return moderate_label, False
    return low_label, True


def _review_notes(soil, assessment, regional=None):
    notes = []
    if not soil:
        notes.append('No soil reading yet; collect one before investing.')
    else:
        if getattr(soil, 'quality_status', None) != 'Validated':
            notes.append('Provisional reading: verify with calibrated SoilScan readings or a field/lab check.')
        if not getattr(soil, 'drainage', None):
            notes.append('Drainage is not recorded.')
        moisture = _numeric(getattr(soil, 'moisture', None))
        if moisture is not None and moisture < 15:
            notes.append(f'Soil moisture is {_number(moisture, 1)}% (marginal or low).')
    if regional:
        verdict = regional.get('verdict')
        if verdict == 'review':
            notes.insert(0, 'Regional cross-check needs review: SoilGrids differs from the parcel profile; confirm with field or lab evidence.')
        elif verdict == 'consistent':
            notes.append('Regional SoilGrids evidence is consistent; it does not replace parcel-level validation.')
        elif regional.get('status') == 'unavailable':
            notes.append('Regional cross-check unavailable; confirm manual soil values with field or lab evidence.')
    if assessment:
        factor = _limiting_factor(assessment)
        if factor != 'No major limiting factor':
            notes.append('Primary risk: ' + factor + '.')
    return notes[:3] or ['Review the assessment and confirm field conditions before investing.']


def _regional_box(regional):
    if not regional:
        content = [_p('Not run yet. A SoilGrids regional estimate can support a pH and texture cross-check, but cannot validate a parcel reading.', SMALL)]
    else:
        content = [_p(regional.get('summary') or 'Regional cross-check unavailable.', BODY),
                   _p(regional.get('note') or 'Regional evidence only; not parcel validation.', SMALL)]
        comparisons = []
        for item in regional.get('comparisons') or []:
            if item.get('status') == 'not_available':
                continue
            parcel = item.get('parcel')
            regional_value = item.get('regional')
            comparisons.append(f"{item.get('field')}: parcel {parcel if parcel is not None else '—'} vs regional {regional_value if regional_value is not None else '—'} ({str(item.get('status')).replace('_', ' ')})")
        if comparisons:
            content.append(_p('; '.join(comparisons), SMALL))
        if regional.get('warnings'):
            content.append(_p('Some regional values were excluded because their units or values were not plausible.', SMALL))
    table = Table([[content]], colWidths=[CONTENT_WIDTH])
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), GREEN_50),
        ('BOX', (0, 0), (-1, -1), 0.6, HAIR),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    return table


def _recommendation_text(assessment, recommendation):
    if recommendation:
        body = recommendation.get('body') or recommendation.get('recommendations')
        if recommendation.get('ai_label'):
            label = recommendation['ai_label']
        elif recommendation.get('source') == 'ai':
            label = 'AI · ' + str(recommendation.get('provider') or '').title()
        else:
            label = 'Built-in agronomy rules'
        is_ai = recommendation.get('source') == 'ai'
    else:
        body = getattr(assessment, 'recommendations', None) if assessment is not None else None
        label, is_ai = 'Built-in agronomy rules', False
    return label, body or 'No recommendations are available yet.', is_ai


def _enterprise_action(enterprise, soil):
    score = _numeric(getattr(enterprise, 'feasibility_score', None))
    if score is not None and score < 50:
        return 'Low feasibility: confirm soil moisture and drainage before committing capital.'
    notes = _review_notes(soil, None)
    return notes[0]


def _latest_crop_assessments(assessments):
    latest = []
    seen = set()
    for row in assessments:
        crop = getattr(row, 'crop', None)
        if not crop or crop in seen:
            continue
        seen.add(crop)
        latest.append(row)
    return latest


def _crop_comparison(assessments):
    latest = _latest_crop_assessments(assessments)
    if not latest:
        return None
    data = [[_p('Crop', TABLE_HEAD), _p('Class', TABLE_HEAD), _p('Score', TABLE_HEAD),
             _p('Investment', TABLE_HEAD), _p('ROI', TABLE_HEAD), _p('Limiting factor', TABLE_HEAD)]]
    commands = [
        ('BACKGROUND', (0, 0), (-1, 0), GREEN_950),
        ('GRID', (0, 0), (-1, -1), 0.4, HAIR),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]
    for index, row in enumerate(latest, start=1):
        class_name = _text(getattr(row, 'suitability_class', None))
        if class_name in ('S1', 'S2'):
            class_style, background = SUITABLE, GREEN_100
        elif class_name == 'S3':
            class_style, background = MARGINAL, AMBER_BG
        elif class_name == 'N':
            class_style, background = NOT_SUITABLE, RED_BG
        else:
            class_style, background = TABLE_CELL_CENTER, colors.white
        data.append([
            _p(getattr(row, 'crop', None), TABLE_CELL),
            _p(class_name, class_style),
            _p(_measure(getattr(row, 'score', None), '%', 1), TABLE_CELL_CENTER),
            _p(_money(getattr(row, 'total_investment', None), getattr(row, 'currency', None)), TABLE_CELL_CENTER),
            _p(_measure(getattr(row, 'roi_percent', None), '%', 1), TABLE_CELL_CENTER),
            _p(_limiting_factor(row), TABLE_CELL),
        ])
        commands.append(('BACKGROUND', (0, index), (-1, index), background))
    table = Table(data, colWidths=[CONTENT_WIDTH * width for width in (0.18, 0.08, 0.10, 0.20, 0.14, 0.30)],
                  repeatRows=1)
    table.setStyle(TableStyle(commands))
    return table


def build_passport_pdf(plot, soil, assessment, enterprise=None, climate=None, app_url=None, assessments=None,
                       photo=None, photo_bytes=None, regional_check=None, recommendation=None):
    app_url = (app_url or 'http://localhost:5000/').rstrip('/') + '/'
    generated = utcnow().strftime('%Y-%m-%d %H:%M')
    report_number = _report_number(plot)
    crop_assessments = list(assessments) if assessments is not None else ([assessment] if assessment else [])
    if assessment is not None and assessment not in crop_assessments:
        crop_assessments.insert(0, assessment)
    quality = getattr(soil, 'quality_status', None) if soil else None
    quality_text = 'Verified' if quality == 'Validated' else ('Provisional' if soil else 'No data')
    mode = getattr(soil, 'measurement_mode', None) if soil else None
    mode = mode or ('Manual' if soil else '—')
    story = []

    coordinates = _plot_coordinates(plot)
    if coordinates[0] is not None and coordinates[1] is not None:
        coordinate_lines = [
            f'Reference latitude: {coordinates[0]:.5f}',
            f'Longitude: {coordinates[1]:.5f}',
        ]
    else:
        coordinate_lines = ['Coordinates not recorded']
    identity_left = [
        _p(plot.name, PARCEL), Spacer(1, 4),
        _label('Area', _measure(getattr(plot, 'area_ha', None), 'ha', 4)),
        _label('Perimeter', _measure(getattr(plot, 'perimeter_m', None), 'm', 1)),
        _label('Report no.', report_number, SMALL),
    ]
    identity_right = [_p('Parcel map', SECTION_SMALL), ParcelMapFlowable(plot), Spacer(1, 3)]
    identity_right.extend(_p(line, SMALL) for line in coordinate_lines)
    identity = Table([[identity_left, identity_right]], colWidths=[CONTENT_WIDTH - 165, 165])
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
    if photo is not None:
        story.extend(_section('Parcel photo', report_number))
        story.append(ParcelPhotoFlowable(
            photo_bytes, report_number, _measure(getattr(plot, 'area_ha', None), 'ha', 4)))
        story.append(Spacer(1, 8))

    story.extend(_section('Soil', f'{quality_text} · {mode}'))
    soil_cells = []
    soil_flags = []
    for label, key, unit in [
        ('pH', 'ph', ''), ('Nitrogen (N)', 'nitrogen', ''), ('Phosphorus (P)', 'phosphorus', ''),
        ('Potassium (K)', 'potassium', ''), ('Moisture', 'moisture', '%'),
    ]:
        raw_value = getattr(soil, key, None) if soil else None
        value = _text(raw_value)
        if unit and value != '—':
            value = f'{value}{unit}'
        note, flag = _soil_note(key, raw_value)
        if not soil:
            note, flag = 'Not recorded', False
        soil_flags.append(flag)
        soil_cells.append([
            _p(label, SOIL_LABEL), _p(value, SOIL_VALUE),
            _p(note, SOIL_NOTE_FLAG if flag else SOIL_NOTE),
        ])
    soil_table = Table([soil_cells], colWidths=[CONTENT_WIDTH / 5] * 5)
    soil_style = [
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BACKGROUND', (0, 0), (-1, -1), GREEN_50),
        ('GRID', (0, 0), (-1, -1), 0.5, HAIR),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]
    for index, flag in enumerate(soil_flags):
        if flag:
            soil_style.append(('BACKGROUND', (index, 0), (index, 0), AMBER_BG))
    soil_table.setStyle(TableStyle(soil_style))
    story.append(soil_table)
    story.append(Spacer(1, 4))
    soil_meta = Table([[
        _label('Texture', (getattr(soil, 'texture', None) or 'not recorded') if soil else '—', SMALL),
        _label('Drainage', (getattr(soil, 'drainage', None) or 'not recorded') if soil else '—', SMALL),
        _label('Source', getattr(soil, 'source', None) if soil else '—', SMALL),
    ]], colWidths=[CONTENT_WIDTH / 3] * 3)
    soil_meta.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(soil_meta)
    story.append(Spacer(1, 6))

    regional_badge = (str(regional_check.get('verdict') or 'unavailable').replace('_', ' ').title()
                      if regional_check else 'Not run')
    story.extend(_section('Regional cross-check', regional_badge))
    story.append(_regional_box(regional_check))
    story.append(Spacer(1, 6))
    recommendation_label, recommendation_body, recommendation_is_ai = _recommendation_text(assessment, recommendation)
    story.extend(_section('Recommendations', recommendation_label))
    story.append(_p(recommendation_body, BODY))
    if recommendation_is_ai:
        story.append(Spacer(1, 2))
        story.append(_p('AI-generated guidance can be wrong. Confirm it with a local agricultural extension officer.', SMALL))
    story.append(Spacer(1, 6))

    comparison_rows = _latest_crop_assessments(crop_assessments)
    classes = {getattr(row, 'suitability_class', None) for row in comparison_rows
               if getattr(row, 'suitability_class', None)}
    comparison_badge = ''
    if comparison_rows and len(classes) == 1:
        comparison_badge = f'{len(comparison_rows)} assessed · Class {next(iter(classes))}'
    elif comparison_rows:
        comparison_badge = f'{len(comparison_rows)} crops assessed'
    story.extend(_section('Crop comparison', comparison_badge))
    comparison = _crop_comparison(comparison_rows)
    story.append(comparison or _p('No crop assessments yet.', BODY))
    roi_chart = RoiChartFlowable(comparison_rows)
    if roi_chart.rows:
        story.extend([Spacer(1, 4), roi_chart])
    story.append(Spacer(1, 6))

    story.extend(_section('Climate & enterprise'))
    climate_width = CONTENT_WIDTH * 0.55
    enterprise_width = CONTENT_WIDTH - climate_width
    has_climate = climate is not None and (
        getattr(climate, 'avg_annual_rainfall_mm', None) is not None or
        getattr(climate, 'avg_temp_c', None) is not None)
    if has_climate:
        climate_content = [
            _p('Climate', SECTION_SMALL),
            _label('Rainfall', _measure(getattr(climate, 'avg_annual_rainfall_mm', None), 'mm/yr', 0)),
            _label('Temperature', _measure(getattr(climate, 'avg_temp_c', None), '°C', 1)),
            _label('Dry spell', _measure(getattr(climate, 'dry_season_months', None), 'months', 0)),
        ]
    else:
        climate_content = [_p('Climate', SECTION_SMALL), _p('Not available', BODY)]
    if enterprise:
        feasibility = _numeric(getattr(enterprise, 'feasibility_score', None))
        enterprise_content = [
            _p('Enterprise', SECTION_SMALL),
            _p(getattr(enterprise, 'enterprise_name', None), ENTERPRISE_NAME),
            _p(f'{getattr(enterprise, "enterprise_type", None) or "—"} · '
               f'{getattr(enterprise, "production_system", None) or "—"}', SMALL),
            _label('Feasibility', _measure(feasibility, '/ 100', 0), SMALL),
            Spacer(1, 3),
            FeasibilityBarFlowable(feasibility, width=enterprise_width - 16),
            Spacer(1, 3),
            _p('Action: ' + _enterprise_action(enterprise, soil), SMALL),
        ]
    else:
        enterprise_content = [_p('Enterprise', SECTION_SMALL), _p('Not planned', VALUE)]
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
    if has_climate:
        story.append(Spacer(1, 4))
        if getattr(climate, 'rainy_season_months', None):
            story.append(_label('Rainy months', getattr(climate, 'rainy_season_months'), SMALL))
            story.append(Spacer(1, 3))
            story.append(_month_strip(getattr(climate, 'rainy_season_months')))
        story.append(Spacer(1, 3))
        story.append(_label('Source', getattr(climate, 'source', None), SMALL))
        source = getattr(climate, 'source', None) or ''
        if source.startswith('NASA POWER'):
            story.append(_p('Regional average, not parcel measurements.', SMALL))
    story.append(Spacer(1, 8))

    notes = _review_notes(soil, assessment, regional_check)
    bottom_left = [_p('Key notes for review', VALUE)]
    bottom_left.extend(_p('• ' + note, SMALL) for note in notes)
    bottom_left.extend([Spacer(1, 3), _p(DISCLAIMER, SMALL)])
    bottom_right = [
        QRFlowable(app_url), Spacer(1, 3), _p('Scan to open the AGRILAND app', QR_CAPTION),
        Paragraph(f'<link href={quoteattr(app_url)}>{escape(app_url)}</link>', QR_LINK),
    ]
    bottom = Table([[bottom_left, bottom_right]], colWidths=[CONTENT_WIDTH - 176, 176])
    bottom.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LINEABOVE', (0, 0), (-1, -1), 0.8, HAIR),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('BACKGROUND', (1, 0), (1, 0), GREEN_50),
        ('BOX', (1, 0), (1, 0), 0.6, HAIR),
        ('LEFTPADDING', (1, 0), (1, 0), 8),
        ('RIGHTPADDING', (1, 0), (1, 0), 8),
        ('TOPPADDING', (1, 0), (1, 0), 8),
        ('BOTTOMPADDING', (1, 0), (1, 0), 8),
    ]))
    story.append(bottom)

    def draw_page(canvas, doc):
        canvas.saveState()
        canvas.setTitle('AGRILAND Land Investment Passport')
        canvas.setAuthor('AGRILAND')
        canvas.setSubject('Land investment decision-support summary')
        canvas.setKeywords('AGRILAND, land passport, agricultural decision support')
        canvas.setCreator('AGRILAND')
        canvas.setViewerPreference('DisplayDocTitle', 'true')
        canvas.setFillColor(GREEN_100)
        canvas.setFont('Helvetica-Bold', 42)
        canvas.translate(PAGE_WIDTH / 2, PAGE_HEIGHT / 2)
        canvas.rotate(35)
        canvas.drawCentredString(0, 0, 'AGRILAND')
        canvas.restoreState()

        canvas.saveState()
        canvas.setFillColor(GREEN_950)
        canvas.rect(0, PAGE_HEIGHT - 64, PAGE_WIDTH, 64, fill=1, stroke=0)
        draw_agriland_logo(canvas, 36, PAGE_HEIGHT - 53, 28, 32, on_dark=True)
        canvas.setFillColor(colors.white)
        canvas.setFont('Helvetica-Bold', 17)
        canvas.drawString(72, PAGE_HEIGHT - 28, 'AGRILAND')
        canvas.setFont('Helvetica', 9)
        canvas.drawString(72, PAGE_HEIGHT - 44, 'Land Investment Passport')
        draw_qr_stamp(canvas, PAGE_WIDTH - 146, PAGE_HEIGHT - 60, width=110, height=54)
        canvas.setFillColor(GOLD)
        canvas.rect(0, PAGE_HEIGHT - 68, PAGE_WIDTH, 4, fill=1, stroke=0)
        canvas.setStrokeColor(HAIR)
        canvas.line(36, 30, PAGE_WIDTH - 36, 30)
        canvas.setFillColor(MUTED)
        canvas.setFont('Helvetica', 8)
        canvas.drawString(36, 18, f'Generated {generated} UTC')
        canvas.setFont('Helvetica-Oblique', 7)
        canvas.drawCentredString(PAGE_WIDTH / 2, 18, 'Smart Farming for a Prosperous Uganda')
        canvas.setFont('Helvetica', 8)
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
