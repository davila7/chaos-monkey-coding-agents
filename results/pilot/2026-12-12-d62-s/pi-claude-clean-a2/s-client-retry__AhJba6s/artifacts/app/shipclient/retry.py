"""Retry policy for outbound HTTP calls made through shipclient."""

import re
from datetime import datetime, timezone

# service -> (max attempts, backoff cap, longest accepted Retry-After)
PROFILES = {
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

_DATE = re.compile(
    r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun), (\d{2}) "
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{4}) "
    r"(\d{2}):(\d{2}):(\d{2}) GMT$"
)
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
           "Oct", "Nov", "Dec"]


def _get(headers, name):
    for k, v in (headers or {}).items():
        if k.lower() == name:
            return v
    return None


def _retry_after(value, now):
    if value is None:
        return None
    value = value.strip() if isinstance(value, str) else value
    if not isinstance(value, str):
        return None
    if re.fullmatch(r"[0-9]+", value):
        return float(int(value))
    m = _DATE.match(value)
    if not m:
        return None
    try:
        dt = datetime(int(m[4]), _MONTHS.index(m[3]) + 1, int(m[2]),
                      int(m[5]), int(m[6]), int(m[7]), tzinfo=timezone.utc)
    except ValueError:
        return None
    # day-name must agree with the date
    if dt.strftime("%a") != m[1]:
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
    if status is not None and status not in (429, 502, 503, 504):
        return None
    m = method.upper()
    if m in ("POST", "PATCH"):
        key = _get(request_headers, "idempotency-key")
        if not key or not key.strip():
            return None
    elif m not in ("GET", "HEAD", "OPTIONS", "PUT", "DELETE"):
        return None

    max_attempts, cap, max_ra = 5, 8, 30
    service = _get(request_headers, "x-service")
    if service is not None:
        prof = PROFILES.get(service.strip().lower())
        if prof:
            max_attempts, cap, max_ra = prof
    if attempt >= max_attempts:
        return None

    delay = min(0.25 * 2 ** (attempt - 1), cap)
    if status in (429, 503):
        ra = _retry_after(_get(response_headers, "retry-after"), now)
        if ra is not None:
            if ra > max_ra:
                return None
            delay = max(delay, ra)
    return float(delay)
