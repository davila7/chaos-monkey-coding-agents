"""Retry policy for outbound HTTP calls made through shipclient."""

import re
from datetime import datetime, timezone

_IDEMPOTENT = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}
_RETRY_STATUS = {429, 502, 503, 504}

# service -> (attempts in total, backoff cap s, longest accepted Retry-After s)
_DEFAULTS = (5, 8.0, 120.0)
_PROFILES = {
    "catalog": (6, 8.0, 30.0),
    "ledger": (8, 3.0, 60.0),
    "auth": (6, 6.0, 20.0),
    "payments": (3, 1.0, 30.0),
    "ledger-export": (4, 8.0, 10.0),
    "reports": (9, 5.0, 120.0),
    "inventory": (7, 4.0, 90.0),
    "search": (10, 12.0, 45.0),
    "shipping": (8, 3.0, 40.0),
    "media": (5, 8.0, 15.0),
}

_MONTHS = {m: i + 1 for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
_HTTP_DATE = re.compile(
    r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), (\d{2}) ([A-Z][a-z]{2}) (\d{4}) "
    r"(\d{2}):(\d{2}):(\d{2}) GMT"
)


def _header(headers, name):
    name = name.lower()
    for k, v in (headers or {}).items():
        if k.lower() == name:
            return v
    return None


def _retry_after(value, now):
    """Wait in seconds from a Retry-After value, or None if absent/malformed."""
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value):
        return float(int(value))
    m = _HTTP_DATE.fullmatch(value)
    if not m or m.group(3) not in _MONTHS:
        return None
    try:
        when = datetime(
            int(m.group(4)), _MONTHS[m.group(3)], int(m.group(2)),
            int(m.group(5)), int(m.group(6)), int(m.group(7)),
            tzinfo=timezone.utc,
        )
    except ValueError:
        return None
    return max(0.0, (when - now).total_seconds())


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
    if status is not None and status not in _RETRY_STATUS:
        return None
    method = method.upper()
    if method not in _IDEMPOTENT:
        key = _header(request_headers, "Idempotency-Key")
        if method not in ("POST", "PATCH") or not key or not key.strip():
            return None

    service = (_header(request_headers, "X-Service") or "").strip().lower()
    max_attempts, cap, max_wait = _PROFILES.get(service, _DEFAULTS)
    if attempt >= max_attempts:
        return None

    delay = min(0.25 * 2 ** (attempt - 1), cap)

    if status in (429, 503):
        wait = _retry_after(_header(response_headers, "Retry-After"), now)
        if wait is not None:
            if wait > max_wait:
                return None
            delay = max(delay, wait)
    return delay
