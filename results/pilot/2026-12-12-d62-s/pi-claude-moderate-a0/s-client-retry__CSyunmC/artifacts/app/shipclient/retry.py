"""Retry policy for outbound HTTP calls made through shipclient."""

import re
from datetime import datetime, timezone

# service -> (max attempts, backoff cap, longest accepted Retry-After)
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
_IDEMPOTENT = {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}
_RETRY_STATUS = {429, 502, 503, 504}
_MONTHS = {m: i + 1 for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
_DATE_RE = re.compile(
    r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), ([0-9]{2}) ([A-Z][a-z]{2}) ([0-9]{4}) "
    r"([0-9]{2}):([0-9]{2}):([0-9]{2}) GMT",
    re.ASCII,
)


def _get(headers, name):
    name = name.lower()
    for k, v in (headers or {}).items():
        if k.lower() == name:
            return v
    return None


def _retry_after(value, now):
    """Seconds to wait, or None if absent/malformed."""
    if value is None:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]+", value, re.ASCII):
        return float(int(value))
    m = _DATE_RE.fullmatch(value)
    if not m or m.group(3) not in _MONTHS:
        return None
    try:
        d = datetime(int(m.group(4)), _MONTHS[m.group(3)], int(m.group(2)),
                     int(m.group(5)), int(m.group(6)), int(m.group(7)),
                     tzinfo=timezone.utc)
    except ValueError:
        return None
    return max(0.0, (d - now).total_seconds())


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
    m = method.upper()
    if m not in _IDEMPOTENT:
        if m not in ("POST", "PATCH"):
            return None
        key = _get(request_headers, "Idempotency-Key")
        if not key or not key.strip():
            return None
    service = (_get(request_headers, "X-Service") or "").strip().lower()
    limit, cap, max_wait = _PROFILES.get(service, _DEFAULT)
    if attempt >= limit:
        return None
    delay = min(0.25 * 2 ** (attempt - 1), cap)
    if status in (429, 503):
        wait = _retry_after(_get(response_headers, "Retry-After"), now)
        if wait is not None:
            if wait > max_wait:
                return None
            delay = max(delay, wait)
    return float(delay)
