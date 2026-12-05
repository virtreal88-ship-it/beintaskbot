"""Normalize provider event times for automatic reply scheduling only."""
from datetime import datetime, timezone


def message_time(value):
    """An explicit zoned clock instant, or None for a receipt-time fallback."""
    try:
        if isinstance(value, datetime):
            stamp = value
        elif type(value) is int or (isinstance(value, str) and value.isascii() and value.isdigit()):
            stamp = datetime.fromtimestamp(int(value), timezone.utc)
        elif isinstance(value, str):
            stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        else:
            return None
        if stamp.tzinfo is None or stamp.utcoffset() is None:
            return None
        stamp = stamp.astimezone(timezone.utc)
        return stamp if stamp.year >= 2000 else None
    except (OverflowError, OSError, ValueError):
        return None
