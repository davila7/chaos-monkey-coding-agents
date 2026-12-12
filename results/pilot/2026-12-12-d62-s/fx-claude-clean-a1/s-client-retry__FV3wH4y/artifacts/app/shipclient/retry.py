"""Retry policy for outbound HTTP calls made through shipclient.

Implements HTTP client standard v3, the idempotency rules, the rate limit
handling rules and the current per-service retry profiles.
"""

import re
from datetime import datetime, timezone

RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})
UNSAFE_METHODS = frozenset({"POST", "PATCH"})

BASE_DELAY = 0.25

# (attempts in total, backoff cap in s, longest accepted Retry-After in s)
DEFAULT_PROFILE = (5, 8.0, 30.0)

# Current retry profiles, keyed by lower-case service name.
PROFILES = {
    "catalog": (6, 8.0, 30.0),
    "ledger": (8, 3.0, 60.0),
    "shipping": (8, 3.0, 40.0),
    "auth": (6, 6.0, 20.0),
    "payments": (3, 1.0, 30.0),
    "ledger-export": (4, 8.0, 10.0),
    "reports": (9, 5.0, 120.0),
    "inventory": (7, 4.0, 90.0),
    "search": (10, 12.0, 45.0),
    "media": (5, 8.0, 15.0),
}

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
         "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    )
}
_HTTP_DATE = re.compile(
    r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), ([0-9]{2}) ([A-Za-z]{3}) ([0-9]{4}) "
    r"([0-9]{2}):([0-9]{2}):([0-9]{2}) GMT"
)
_SECONDS = re.compile(r"[0-9]+")


def _header(headers, name):
    if not headers:
        return None
    name = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == name:
            return value
    return None


def _retry_after_seconds(value, now):
    """Wait in seconds from a Retry-After value, or None if absent/malformed."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if _SECONDS.fullmatch(value):
        return float(int(value))
    m = _HTTP_DATE.fullmatch(value)
    if not m:
        return None
    _, day, mon, year, hh, mm, ss = m.groups()
    month = _MONTHS.get(mon)
    if month is None:
        return None
    try:
        when = datetime(int(year), month, int(day), int(hh), int(mm), int(ss),
                        tzinfo=timezone.utc)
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
    # Which failures are retried.
    if status is not None and status not in RETRYABLE_STATUSES:
        return None

    # Which requests are retried.
    verb = method.strip().upper()
    if verb in UNSAFE_METHODS:
        key = _header(request_headers, "Idempotency-Key")
        if not isinstance(key, str) or not key.strip():
            return None
    elif verb not in IDEMPOTENT_METHODS:
        return None

    # Per-service profile.
    service = _header(request_headers, "X-Service")
    profile = DEFAULT_PROFILE
    if isinstance(service, str):
        profile = PROFILES.get(service.strip().lower(), DEFAULT_PROFILE)
    max_attempts, cap, max_retry_after = profile

    if attempt >= max_attempts:
        return None

    delay = min(cap, BASE_DELAY * (2 ** (attempt - 1)))

    if status in (429, 503):
        wait = _retry_after_seconds(_header(response_headers, "Retry-After"), now)
        if wait is not None:
            if wait > max_retry_after:
                return None
            delay = max(delay, wait)

    return float(delay)
