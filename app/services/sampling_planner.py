"""Create a simple grid of sampling points inside a parcel polygon."""
import math


def plan_points_from_bbox(center_lat, center_lng, area_ha, count=5):
    """
    Approximate sampling points around parcel centre.
    Good enough for field MVP when full polygon densify is not required.
    """
    count = max(1, min(int(count or 5), 12))
    # spread scales lightly with area
    spread = 0.00025 * max(1.0, math.sqrt(max(area_ha or 1.0, 0.1)))
    points = []
    if count == 1:
        points.append(('P1', center_lat, center_lng))
        return points

    # centre + ring
    points.append(('P1', center_lat, center_lng))
    ring = count - 1
    for i in range(ring):
        angle = (2 * math.pi * i) / ring
        lat = center_lat + spread * math.cos(angle)
        lng = center_lng + spread * math.sin(angle) / max(0.2, math.cos(math.radians(center_lat)))
        points.append((f'P{i+2}', lat, lng))
    return points


def plan_from_geojson(geometry, count=5):
    """Use polygon centroid / average of coordinates."""
    if not geometry or geometry.get('type') != 'Polygon':
        return []
    coords = geometry.get('coordinates') or [[]]
    ring = coords[0] if coords else []
    if len(ring) < 3:
        return []
    lngs = [c[0] for c in ring]
    lats = [c[1] for c in ring]
    clat = sum(lats) / len(lats)
    clng = sum(lngs) / len(lngs)
    # rough area not required here
    return plan_points_from_bbox(clat, clng, 1.0, count)
