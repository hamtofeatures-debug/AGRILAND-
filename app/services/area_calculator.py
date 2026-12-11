"""Polygon area & perimeter – works for any location worldwide."""
import math

def calculate_polygon_metrics(coordinates):
    """
    coordinates: list of [lng, lat] (GeoJSON order)
    Returns acres, hectares, sqm, perimeter (metres).
    """
    if not coordinates or len(coordinates) < 3:
        return {'acres': 0, 'hectares': 0, 'sqm': 0, 'perimeter': 0}

    coords = list(coordinates)
    if coords[0] != coords[-1]:
        coords.append(coords[0])

    ref_lat = coords[0][1]
    ref_lng = coords[0][0]

    def to_xy(lng, lat):
        x = (lng - ref_lng) * 111320 * math.cos(math.radians(ref_lat))
        y = (lat - ref_lat) * 110540
        return x, y

    xy = [to_xy(p[0], p[1]) for p in coords]

    area = 0.0
    peri = 0.0
    for i in range(len(xy) - 1):
        x1, y1 = xy[i]
        x2, y2 = xy[i + 1]
        area += x1 * y2 - x2 * y1
        peri += math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2)

    area_sqm = abs(area) / 2.0
    return {
        'sqm': round(area_sqm, 2),
        'hectares': round(area_sqm / 10000.0, 4),
        'acres': round(area_sqm / 4046.856, 4),
        'perimeter': round(peri, 2)
    }
