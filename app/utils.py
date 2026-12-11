"""Small shared helpers."""
from datetime import datetime, timezone


def utcnow():
    """Naive UTC 'now', evaluated at call time (use as a SQLAlchemy callable default)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
