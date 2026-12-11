import math

# A reading counts as "on the planned point" within this distance.
MAX_DISTANCE_M = 50.0
# Phone GPS worse than this is flagged (it can still be saved).
POOR_ACCURACY_M = 30.0


def haversine_m(lat1, lng1, lat2, lng2):
    """Great-circle distance in metres between two lat/lng points."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def valid_fix(lat, lng):
    return (lat is not None and lng is not None and not math.isnan(lat) and not math.isnan(lng)
            and -90 <= lat <= 90 and -180 <= lng <= 180)


def gps_assessment(point, lat, lng, accuracy):
    """Compare a GPS fix with the planned sampling point.

    Returns {distance_m, notes, downgrade}; `downgrade` is True when the reading was taken too far
    from the point to be verified automatically. No point or no fix gives distance_m=None.
    """
    if point is None or not valid_fix(lat, lng):
        return {'distance_m': None, 'notes': ['No GPS position was recorded.'], 'downgrade': False}
    distance = haversine_m(lat, lng, point.lat, point.lng)
    notes, downgrade = [], False
    if distance > MAX_DISTANCE_M:
        notes.append(f'Taken {distance:.0f} m from planned point {point.point_code} (limit {MAX_DISTANCE_M:.0f} m).')
        downgrade = True
    if accuracy is not None and accuracy > POOR_ACCURACY_M:
        notes.append(f'GPS accuracy was low (about {accuracy:.0f} m).')
    return {'distance_m': round(distance, 1), 'notes': notes, 'downgrade': downgrade}
