"""Small shared helpers."""
from datetime import datetime, timedelta, timezone


def utcnow():
    """Naive UTC 'now', evaluated at call time (use as a SQLAlchemy callable default)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_client_time(value):
    """Parse an ISO-8601 timestamp supplied by the app for offline readings.

    Returns a naive UTC datetime, or None when the value is missing, invalid,
    or implausibly far in the future (those fall back to the server time).
    """
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    if dt > utcnow() + timedelta(days=1):
        return None
    return dt
