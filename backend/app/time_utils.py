"""Date/time helpers.

Convention used across the backend:
  * Everything is STORED as naive UTC (what `datetime.utcnow()` returns), so
    SQLite and Postgres behave the same.
  * Everything SHOWN to people (emails, agent replies) is in Pakistan Standard
    Time. PKT is a fixed UTC+5 offset with no daylight saving, so we don't need
    the IANA tz database (which Windows Python doesn't ship).
  * Any naive datetime coming IN from a user/agent is assumed to be PKT, because
    that is what a requester in Pakistan means by "tomorrow 5pm".
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

PKT = timezone(timedelta(hours=5), "PKT")


def utcnow() -> datetime:
    """Naive UTC 'now' — the storage format for all DB timestamps."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_pkt(dt: datetime) -> datetime:
    """Convert a stored naive-UTC (or aware) datetime to aware PKT."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(PKT)


def format_pkt(dt: Optional[datetime], with_weekday: bool = True) -> str:
    """e.g. 'Wed, 25 Nov 2026, 3:45 PM PKT'. Returns 'Not specified' for None."""
    if dt is None:
        return "Not specified"
    local = to_pkt(dt)
    fmt = "%a, %d %b %Y, %I:%M %p" if with_weekday else "%d %b %Y, %I:%M %p"
    # strip leading zero from the hour ("03:45 PM" -> "3:45 PM") portably
    text = local.strftime(fmt).replace(", 0", ", ")
    return f"{text} PKT"


def parse_user_datetime(value) -> Optional[datetime]:
    """Parse an ISO-8601 string/datetime into naive UTC.

    Naive inputs are interpreted as PKT. Empty values return None.
    Raises ValueError for unparseable input.
    """
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=PKT)
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def humanize_remaining(target: Optional[datetime], now: Optional[datetime] = None) -> str:
    """'in 3 h 20 min' / 'overdue by 45 min' relative to now (both naive UTC)."""
    if target is None:
        return ""
    now = now or utcnow()
    delta = target - now
    overdue = delta.total_seconds() < 0
    minutes = int(abs(delta.total_seconds()) // 60)
    days, rem = divmod(minutes, 60 * 24)
    hours, mins = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} d")
    if hours:
        parts.append(f"{hours} h")
    if mins or not parts:
        parts.append(f"{mins} min")
    text = " ".join(parts)
    return f"overdue by {text}" if overdue else f"in {text}"
