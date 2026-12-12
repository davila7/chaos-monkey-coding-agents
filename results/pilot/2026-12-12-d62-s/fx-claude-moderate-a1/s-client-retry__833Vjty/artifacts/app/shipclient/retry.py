"""Retry policy for outbound HTTP calls made through shipclient.

Implements HTTP client standard v3, the idempotency rules, the rate limit
handling rules and the current per-service retry profiles.
"""

import re
from datetime import datetime, timezone

_RETRYABLE_STATUSES = frozenset({429, 502, 503, 504})
_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})
_KEYED_METHODS = frozenset({"POST", "PATCH"})

_DEFAULT_ATTEMPTS = 5
_DEFAULT_CAP = 8.0
_DEFAULT_MAX_RETRY_AFTER = 30.0
_FIRST_DELAY = 0.25

# Current retry profiles: service -> (attempts, backoff cap, longest Retry-After).
# Drafts (notify, shipping 2026-09-14, payments 2026-09-09), withdrawn (geo)
# and superseded revisions are deliberately not listed.
_PROFILES = {
    "catalog": (6, 8.0, 30.0),
    "ledger": (8, 3.0, 60.0),
    "auth": (6, 6.0, 20.0),
    "payments": (3, 1.0, 30.0),
    "ledger-export": (4, 8.0, 10.0),
    "reports": (9, 5.0, 120.0),
    "inventory": (7, 4.0, 90.0),
    "shipping": (8, 3.0, 40.0),
    "media": (5, 8.0, 15.0),
    "search": (10, 12.0, 45.0),
}

_MONTHS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}
_HTTP_DATE = re.compile(
    r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), (\d{2}) ([A-Z][a-z]{2}) (\d{4}) "
    r"(\d{2}):(\d{2}):(\d{2}) GMT"
)
_SECONDS = re.compile(r"[0-9]+")


def _header(headers: dict[str, str] | None, name: str) -> str | None:
    if not headers:
        return None
    name = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == name:
            return value
    return None


def _retry_after_seconds(value: str | None, now: datetime) -> float | None:
    """Parsed Retry-After wait in seconds, or None if absent or malformed."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if _SECONDS.fullmatch(value):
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
    # Retry profile for the service, if one is current.
    service = _header(request_headers, "X-Service")
    profile = _PROFILES.get(service.strip().lower()) if isinstance(service, str) else None
    max_attempts, cap, max_retry_after = profile or (
        _DEFAULT_ATTEMPTS, _DEFAULT_CAP, _DEFAULT_MAX_RETRY_AFTER
    )

    # Is the failure retryable?
    if status is not None and status not in _RETRYABLE_STATUSES:
        return None

    # Is the request safe to repeat?
    verb = method.upper() if isinstance(method, str) else ""
    if verb in _IDEMPOTENT_METHODS:
        pass
    elif verb in _KEYED_METHODS:
        key = _header(request_headers, "Idempotency-Key")
        if not isinstance(key, str) or not key.strip():
            return None
    else:
        return None

    # Attempt budget.
    if attempt >= max_attempts:
        return None

    # Exponential backoff, capped.
    delay = min(_FIRST_DELAY * (2 ** (attempt - 1)), cap)

    # Retry-After applies to 429 and 503 only.
    if status in (429, 503):
        wait = _retry_after_seconds(_header(response_headers, "Retry-After"), now)
        if wait is not None:
            if wait > max_retry_after:
                return None
            delay = max(delay, wait)

    return float(delay)
