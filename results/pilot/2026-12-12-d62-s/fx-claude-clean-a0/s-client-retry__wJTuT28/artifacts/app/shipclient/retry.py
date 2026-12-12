"""Retry policy for outbound HTTP calls made through shipclient.

Implements HTTP client standard v3, the idempotency rules, the rate limit
handling rules and the current per-service retry profiles.
"""

import re
from datetime import datetime, timezone

_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})
_KEYED_METHODS = frozenset({"POST", "PATCH"})

_BASE_DELAY = 0.25
_DEFAULT_ATTEMPTS = 5
_DEFAULT_CAP = 8.0
_DEFAULT_MAX_RETRY_AFTER = 30.0

# service (lowercase) -> (attempts in total, backoff cap, longest Retry-After)
# Only profiles whose status is "current" are listed.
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
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

_INT_RE = re.compile(r"[0-9]+")
_DATE_RE = re.compile(
    r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), ([0-9]{2}) ([A-Z][a-z]{2}) ([0-9]{4}) "
    r"([0-9]{2}):([0-9]{2}):([0-9]{2}) GMT"
)


def _header(headers: dict[str, str] | None, name: str) -> str | None:
    """Case-insensitive header lookup."""
    if not headers:
        return None
    name = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == name:
            return value
    return None


def _parse_retry_after(value: str | None, now: datetime) -> float | None:
    """Seconds to wait per Retry-After, or None if absent or malformed."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if _INT_RE.fullmatch(value):
        return float(int(value))
    m = _DATE_RE.fullmatch(value)
    if not m:
        return None
    _, day, mon, year, hh, mm, ss = m.groups()
    month = _MONTHS.get(mon)
    if month is None:
        return None
    try:
        when = datetime(
            int(year), month, int(day), int(hh), int(mm), int(ss),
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
    # 1. Is the failure retryable?
    if status is not None and status not in _RETRYABLE_STATUSES:
        return None

    # 2. Is the request safe to repeat?
    m = (method or "").upper()
    if m in _IDEMPOTENT_METHODS:
        pass
    elif m in _KEYED_METHODS:
        key = _header(request_headers, "Idempotency-Key")
        if not isinstance(key, str) or not key.strip():
            return None
    else:
        return None

    # 3. Settings: defaults or the service's current profile.
    attempts, cap, max_retry_after = (
        _DEFAULT_ATTEMPTS, _DEFAULT_CAP, _DEFAULT_MAX_RETRY_AFTER
    )
    service = _header(request_headers, "X-Service")
    if isinstance(service, str):
        profile = _PROFILES.get(service.lower())
        if profile is not None:
            attempts, cap, max_retry_after = profile

    # 4. Attempt limit.
    if attempt >= attempts:
        return None

    # 5. Exponential backoff.
    delay = min(_BASE_DELAY * (2 ** (attempt - 1)), cap)

    # 6. Retry-After for 429 and 503.
    if status in (429, 503):
        wait = _parse_retry_after(_header(response_headers, "Retry-After"), now)
        if wait is not None:
            if wait > max_retry_after:
                return None
            delay = max(delay, wait)

    return float(delay)
