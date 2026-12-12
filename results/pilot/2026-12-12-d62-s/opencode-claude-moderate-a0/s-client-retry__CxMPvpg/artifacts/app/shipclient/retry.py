"""Retry policy for outbound HTTP calls made through shipclient."""

import re
from datetime import datetime, timezone

# service -> (attempt limit, backoff cap, longest accepted Retry-After)
_PROFILES = {
    "catalog": (6, 8, 30),
    "ledger": (8, 3, 60),
    "auth": (6, 6, 20),
    "payments": (3, 1, 30),
    "ledger-export": (4, 8, 10),
    "reports": (9, 5, 120),
    "inventory": (7, 4, 90),
    "search": (10, 12, 45),
    "shipping": (8, 3, 40),
    "media": (5, 8, 15),
}
_DEFAULT = (5, 8, 120)
_RETRYABLE = {429, 502, 503, 504}
_SAFE = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_DATE_RE = re.compile(
    r"([A-Za-z]{3}), ([0-9]{2}) ([A-Za-z]{3}) ([0-9]{4}) ([0-9]{2}):([0-9]{2}):([0-9]{2}) GMT"
)


def _header(headers, name):
    for k, v in (headers or {}).items():
        if k.lower() == name:
            return v
    return None


def _parse_retry_after(value, now):
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value):
        return float(int(value))
    m = _DATE_RE.fullmatch(value)
    if not m:
        return None
    day, mon, year, hh, mm, ss = m.group(1), m.group(3), m.group(4), m.group(5), m.group(6), m.group(7)
    if m.group(1) not in _DAYS or mon not in _MONTHS:
        return None
    try:
        dt = datetime(int(year), _MONTHS.index(mon) + 1, int(m.group(2)),
                      int(hh), int(mm), int(ss), tzinfo=timezone.utc)
    except ValueError:
        return None
    if _DAYS[dt.weekday()] != m.group(1):
        return None
    return max(0.0, (dt - now).total_seconds())


def retry_delay(
    method: str,
    request_headers: dict[str, str],
    attempt: int,
    status: int | None,
    response_headers: dict[str, str],
    now: datetime,
) -> float | None:
    """Seconds to wait before the next attempt, or None to give up.

    `attempt` is the number of the attempt that just failed, 1 for the first.
    `status` is None when there was no response (a connection error).
    `now` is the current time, timezone-aware UTC.
    """
    if status is not None and status not in _RETRYABLE:
        return None
    method = (method or "").upper()
    if method not in _SAFE:
        key = _header(request_headers, "idempotency-key")
        if method not in ("POST", "PATCH") or not key or not key.strip():
            return None

    service = (_header(request_headers, "x-service") or "").strip().lower()
    limit, cap, max_wait = _PROFILES.get(service, _DEFAULT)
    if attempt >= limit:
        return None

    delay = min(0.25 * 2 ** (attempt - 1), float(cap))
    if status in (429, 503):
        wait = _parse_retry_after(_header(response_headers, "retry-after"), now)
        if wait is not None:
            if wait > max_wait:
                return None
            delay = max(delay, wait)
    return delay
