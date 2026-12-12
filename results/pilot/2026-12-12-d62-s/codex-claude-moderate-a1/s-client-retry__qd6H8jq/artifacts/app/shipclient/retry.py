"""Retry policy for outbound HTTP calls made through shipclient."""

import re
from datetime import datetime, timezone

IDEMPOTENT_METHODS = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}
RETRYABLE_STATUSES = {429, 502, 503, 504}
DEFAULT_PROFILE = (5, 8.0, 30.0)
PROFILES = {
    "catalog": (6, 8.0, 30.0),
    "ledger": (8, 3.0, 60.0),
    "payments": (3, 1.0, 30.0),
    "inventory": (7, 4.0, 90.0),
    "auth": (6, 6.0, 20.0),
    "ledger-export": (4, 8.0, 10.0),
    "reports": (9, 5.0, 120.0),
    "shipping": (8, 3.0, 40.0),
    "search": (10, 12.0, 45.0),
    "media": (5, 8.0, 15.0),
}
HTTP_DATE = re.compile(
    r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun), (\d{2}) "
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{4}) "
    r"(\d{2}):(\d{2}):(\d{2}) GMT$",
    re.ASCII,
)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _header(headers, name):
    for key, value in (headers or {}).items():
        if key.lower() == name:
            return value
    return None


def _retry_after_seconds(value, now):
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value, re.ASCII):
        return float(int(value))
    match = HTTP_DATE.match(value)
    if not match:
        return None
    day_name, day, month, year, hour, minute, second = match.groups()
    try:
        moment = datetime(
            int(year), MONTHS.index(month) + 1, int(day),
            int(hour), int(minute), int(second), tzinfo=timezone.utc,
        )
    except ValueError:
        return None
    if moment.strftime("%a") != day_name:
        return None
    return max(0.0, (moment - now).total_seconds())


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
    if status is not None and status not in RETRYABLE_STATUSES:
        return None
    if method.strip().upper() not in IDEMPOTENT_METHODS:
        key = _header(request_headers, "idempotency-key")
        if not key or not key.strip():
            return None

    service = (_header(request_headers, "x-service") or "").strip().lower()
    max_attempts, cap, max_wait = PROFILES.get(service, DEFAULT_PROFILE)
    if attempt >= max_attempts:
        return None

    delay = min(0.25 * 2 ** (attempt - 1), cap)

    if status in (429, 503):
        wait = _retry_after_seconds(_header(response_headers, "retry-after"), now)
        if wait is not None:
            if wait > max_wait:
                return None
            delay = max(delay, wait)
    return delay
