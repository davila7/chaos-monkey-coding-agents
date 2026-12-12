"""Retry policy for outbound HTTP calls made through shipclient."""

import re
from datetime import datetime, timezone

_RETRYABLE_STATUSES = {429, 502, 503, 504}
_IDEMPOTENT_METHODS = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}

_DEFAULT_PROFILE = (5, 8.0, 30.0)  # attempts, backoff cap, longest Retry-After

# Current retry profiles, keyed by lowercase service name.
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

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
         "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    )
}
_DAYS = {"Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"}
_HTTP_DATE = re.compile(
    r"([A-Za-z]{3}), (\d{2}) ([A-Za-z]{3}) (\d{4}) (\d{2}):(\d{2}):(\d{2}) GMT"
)


def _get(headers: dict[str, str], name: str) -> str | None:
    name = name.lower()
    for key, value in headers.items():
        if key.lower() == name:
            return value
    return None


def _retry_after_seconds(value: str | None, now: datetime) -> float | None:
    """Parsed Retry-After wait, or None if absent or malformed."""
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value):
        return float(int(value))
    m = _HTTP_DATE.fullmatch(value)
    if not m:
        return None
    day_name, d, mon, y, hh, mm, ss = m.groups()
    if day_name not in _DAYS or mon not in _MONTHS:
        return None
    try:
        when = datetime(
            int(y), _MONTHS[mon], int(d), int(hh), int(mm), int(ss),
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
    if status is not None and status not in _RETRYABLE_STATUSES:
        return None

    method = method.strip().upper()
    if method not in _IDEMPOTENT_METHODS:
        key = _get(request_headers, "Idempotency-Key")
        if not (method in ("POST", "PATCH") and key is not None and key.strip()):
            return None

    service = _get(request_headers, "X-Service")
    profile = _PROFILES.get(service.strip().lower()) if service else None
    max_attempts, cap, max_wait = profile or _DEFAULT_PROFILE

    if attempt >= max_attempts:
        return None

    delay = min(0.25 * 2 ** (attempt - 1), cap)

    if status in (429, 503):
        wait = _retry_after_seconds(_get(response_headers, "Retry-After"), now)
        if wait is not None:
            if wait > max_wait:
                return None
            delay = max(wait, delay)

    return delay
