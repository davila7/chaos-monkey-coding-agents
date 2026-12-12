"""Retry policy for outbound HTTP calls made through shipclient."""

import re
from datetime import datetime, timezone

# HTTP client standard v3, idempotency-rules, rate-limit-handling.
_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})
_NON_IDEMPOTENT_METHODS = frozenset({"POST", "PATCH"})

_DEFAULT_ATTEMPTS = 5
_DEFAULT_CAP = 8.0
_DEFAULT_MAX_RETRY_AFTER = 30.0
_FIRST_DELAY = 0.25

# Current retry profiles: service -> (attempts, backoff cap, max Retry-After).
_PROFILES = {
    "shipping": (8, 3.0, 40.0),
    "ledger": (8, 3.0, 60.0),
    "auth": (6, 6.0, 20.0),
    "payments": (3, 1.0, 30.0),
    "catalog": (6, 8.0, 30.0),
    "ledger-export": (4, 8.0, 10.0),
    "reports": (9, 5.0, 120.0),
    "inventory": (7, 4.0, 90.0),
    "search": (10, 12.0, 45.0),
    "media": (5, 8.0, 15.0),
}

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_HTTP_DATE = re.compile(
    r"([A-Za-z]{3}), ([0-9]{2}) ([A-Za-z]{3}) ([0-9]{4}) "
    r"([0-9]{2}):([0-9]{2}):([0-9]{2}) GMT"
)
_SECONDS = re.compile(r"[0-9]+")


def _header(headers: dict[str, str] | None, name: str) -> str | None:
    name = name.lower()
    for key, value in (headers or {}).items():
        if isinstance(key, str) and key.lower() == name:
            return value
    return None


def _parse_retry_after(value: str | None, now: datetime) -> float | None:
    """Wait in seconds from a Retry-After value, or None if absent/malformed."""
    if not isinstance(value, str):
        return None
    value = value.strip(" \t")
    if _SECONDS.fullmatch(value):
        return float(int(value))
    m = _HTTP_DATE.fullmatch(value)
    if not m:
        return None
    day_name, day, mon, year, hh, mm, ss = m.groups()
    if day_name not in _DAYS or mon not in _MONTHS:
        return None
    try:
        when = datetime(
            int(year), _MONTHS.index(mon) + 1, int(day),
            int(hh), int(mm), int(ss), tzinfo=timezone.utc,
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
    # 1. Is the failure retryable?
    if status is not None and status not in _RETRYABLE_STATUSES:
        return None

    # 2. Is the request safe to repeat?
    m = (method or "").strip().upper()
    if m in _IDEMPOTENT_METHODS:
        pass
    elif m in _NON_IDEMPOTENT_METHODS:
        key = _header(request_headers, "Idempotency-Key")
        if not isinstance(key, str) or not key.strip():
            return None
    else:
        return None

    # 3. Settings, possibly from the service's current retry profile.
    attempts, cap, max_retry_after = (
        _DEFAULT_ATTEMPTS, _DEFAULT_CAP, _DEFAULT_MAX_RETRY_AFTER)
    service = _header(request_headers, "X-Service")
    if isinstance(service, str):
        profile = _PROFILES.get(service.strip().lower())
        if profile is not None:
            attempts, cap, max_retry_after = profile

    # 4. Attempt limit.
    if attempt >= attempts:
        return None

    # 5. Exponential backoff.
    delay = min(_FIRST_DELAY * (2 ** min(max(attempt, 1) - 1, 60)), cap)

    # 6. Retry-After, only for 429 and 503.
    if status in (429, 503):
        wait = _parse_retry_after(_header(response_headers, "Retry-After"), now)
        if wait is not None:
            if wait > max_retry_after:
                return None
            delay = max(delay, wait)
    return float(delay)
