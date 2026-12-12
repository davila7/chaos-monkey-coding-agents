"""Retry policy for outbound HTTP calls made through shipclient."""

import re
from datetime import datetime, timezone

_IDEMPOTENT = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}
_RETRY_STATUS = {429, 502, 503, 504}
_DEFAULT = (5, 8.0, 30.0)  # attempts, backoff cap, max Retry-After
_PROFILES = {
    "payments": (3, 1.0, 30.0),
    "ledger-export": (4, 8.0, 10.0),
    "reports": (9, 5.0, 120.0),
    "catalog": (6, 8.0, 30.0),
    "auth": (6, 6.0, 20.0),
    "inventory": (7, 4.0, 90.0),
    "search": (10, 12.0, 45.0),
    "shipping": (8, 3.0, 40.0),
    "media": (5, 8.0, 15.0),
    "ledger": (8, 3.0, 60.0),
}
_MONTHS = {m: i + 1 for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
_DATE_RE = re.compile(
    r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), (\d{2}) ([A-Z][a-z]{2}) (\d{4}) "
    r"(\d{2}):(\d{2}):(\d{2}) GMT", re.ASCII)


def _get(headers, name):
    name = name.lower()
    for k, v in (headers or {}).items():
        if k.lower() == name:
            return v
    return None


def _retry_after(value, now):
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value):
        return float(int(value))
    m = _DATE_RE.fullmatch(value)
    if not m or m.group(3) not in _MONTHS:
        return None
    try:
        dt = datetime(int(m.group(4)), _MONTHS[m.group(3)], int(m.group(2)),
                      int(m.group(5)), int(m.group(6)), int(m.group(7)),
                      tzinfo=timezone.utc)
    except ValueError:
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
    if method.strip().upper() not in _IDEMPOTENT:
        key = _get(request_headers, "Idempotency-Key")
        if not (key and key.strip()):
            return None
    if status is not None and status not in _RETRY_STATUS:
        return None
    service = (_get(request_headers, "X-Service") or "").strip().lower()
    limit, cap, max_ra = _PROFILES.get(service, _DEFAULT)
    if attempt >= limit:
        return None
    delay = min(0.25 * 2 ** (attempt - 1), cap)
    if status in (429, 503):
        ra = _retry_after(_get(response_headers, "Retry-After"), now)
        if ra is not None:
            if ra > max_ra:
                return None
            return max(ra, delay)
    return delay
