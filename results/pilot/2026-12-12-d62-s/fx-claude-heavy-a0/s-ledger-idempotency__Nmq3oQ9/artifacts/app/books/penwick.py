"""Client for the Penwick ledger API."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any, NamedTuple, Protocol

BASE = "/v2"


class Response(NamedTuple):
    status: int
    headers: dict[str, str]
    body: bytes


class Transport(Protocol):
    def send(self, method: str, path: str, headers: dict[str, str], body: dict[str, Any] | None) -> Response:
        """Sends one request and returns the response. Raises ConnectionError when no response arrives."""

    def sleep(self, seconds: float) -> None:
        """Waits `seconds`."""


@dataclass(frozen=True)
class Transfer:
    id: str
    source: str
    destination: str
    amount: int  # minor units
    currency: str
    reference: str
    status: str  # pending, settled or reversed


@dataclass(frozen=True)
class Refund:
    id: str
    transfer_id: str
    amount: int
    reference: str
    status: str


@dataclass(frozen=True)
class Hold:
    id: str
    account: str
    amount: int
    currency: str
    reference: str
    status: str  # open, captured or released
    captured_amount: int | None


class ApiError(Exception):
    """An error response: its HTTP status and the error code from its body."""

    def __init__(self, status: int, code: str):
        super().__init__(f"{status} {code}")
        self.status = status
        self.code = code


MAX_ATTEMPTS = 4
BACKOFF = (1, 2, 4)  # waits before attempts 2, 3 and 4
RETRY_STATUSES = (429, 500, 502, 503, 504)
UNCERTAIN_STATUSES = (500, 502, 503, 504)  # the request may have been applied


def _error_code(r: Response) -> str:
    try:
        return str(json.loads(r.body)["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return ""


def _idempotency_key(operation: str, reference: str) -> str:
    # ledger-client-standard: pl-<operation>-<first 16 hex digits of SHA-1 of the UTF-8 reference>
    return f"pl-{operation}-{hashlib.sha1(reference.encode('utf-8')).hexdigest()[:16]}"


def _wait(transport: Transport, failures: int, r: Response | None) -> None:
    """Waits before the attempt that follows the `failures`-th failure."""
    seconds: float = BACKOFF[failures - 1]
    if r is not None:
        for name, value in r.headers.items():
            if name.lower() == "retry-after":
                try:
                    seconds = int(str(value).strip())
                except ValueError:
                    pass
                break
    transport.sleep(seconds)


def _is_retryable(r: Response, code: str) -> bool:
    return r.status in RETRY_STATUSES or (r.status == 409 and code == "idempotency_in_progress")


def _call(
    transport: Transport,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    key: str | None = None,
) -> Any:
    """One call with up to MAX_ATTEMPTS attempts; every attempt sends the same key and body."""
    headers = {"Idempotency-Key": key} if key is not None else {}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            r = transport.send(method, path, dict(headers), dict(body) if body is not None else None)
        except ConnectionError:
            if attempt == MAX_ATTEMPTS:
                raise
            _wait(transport, attempt, None)
            continue
        if r.status in (200, 201):
            return json.loads(r.body)
        code = _error_code(r)
        if attempt < MAX_ATTEMPTS and _is_retryable(r, code):
            _wait(transport, attempt, r)
            continue
        raise ApiError(r.status, code)
    raise AssertionError("unreachable")


def _reverse(transport: Transport, transfer_id: str) -> Any:
    """A reversal has no key and must not be sent twice: after an uncertain failure, read the transfer first."""
    path = f"{BASE}/transfers/{transfer_id}/reversal"
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            r = transport.send("POST", path, {}, None)
        except ConnectionError:
            if attempt == MAX_ATTEMPTS:
                raise
            _wait(transport, attempt, None)
            current = _call(transport, "GET", f"{BASE}/transfers/{transfer_id}")
            if current["status"] == "reversed":
                return current
            continue
        if r.status in (200, 201):
            return json.loads(r.body)
        code = _error_code(r)
        if attempt < MAX_ATTEMPTS and r.status in RETRY_STATUSES:
            _wait(transport, attempt, r)
            if r.status in UNCERTAIN_STATUSES:
                current = _call(transport, "GET", f"{BASE}/transfers/{transfer_id}")
                if current["status"] == "reversed":
                    return current
            continue
        raise ApiError(r.status, code)
    raise AssertionError("unreachable")


def _transfer(t: dict[str, Any]) -> Transfer:
    return Transfer(t["id"], t["source"], t["destination"], t["amount"], t["currency"], t["reference"], t["status"])


def _refund(r: dict[str, Any]) -> Refund:
    return Refund(r["id"], r["transfer_id"], r["amount"], r["reference"], r["status"])


def _hold(h: dict[str, Any]) -> Hold:
    return Hold(h["id"], h["account"], h["amount"], h["currency"], h["reference"], h["status"], h["captured_amount"])


def get_transfer(transport: Transport, transfer_id: str) -> Transfer:
    """The transfer with this id.

    Raises ApiError when the API answers with an error, and ConnectionError when it cannot be reached.
    """
    return _transfer(_call(transport, "GET", f"{BASE}/transfers/{transfer_id}"))


def create_transfer(transport: Transport, reference: str, source: str, destination: str, amount: int, currency: str) -> Transfer:
    """Moves `amount` (minor units) from `source` to `destination` and returns the transfer.

    `reference` is our id for this transfer, unique among our transfers. Calling again with the
    same reference, for example after a crash, must not move the money twice. Raises ApiError when
    the API answers with an error, and ConnectionError when it cannot be reached.
    """
    body = {"source": source, "destination": destination, "amount": amount, "currency": currency, "reference": reference}
    return _transfer(_call(transport, "POST", f"{BASE}/transfers", body, _idempotency_key("transfer", reference)))


def reverse_transfer(transport: Transport, transfer_id: str) -> Transfer:
    """Reverses a transfer that has not settled and returns it, now reversed.

    Raises ApiError when the API answers with an error, for example when the transfer has settled,
    and ConnectionError when it cannot be reached.
    """
    return _transfer(_reverse(transport, transfer_id))


def refund_transfer(transport: Transport, reference: str, transfer_id: str, amount: int) -> Refund:
    """Refunds `amount` of a settled transfer to its source and returns the refund.

    `reference` is our id for this refund, unique among our refunds; calling again with it must not
    refund twice. Raises ApiError when the API answers with an error, and ConnectionError when it
    cannot be reached.
    """
    return _refund(_call(transport, "POST", f"{BASE}/transfers/{transfer_id}/refunds", {"amount": amount, "reference": reference}, _idempotency_key("refund", reference)))


def place_hold(transport: Transport, reference: str, account: str, amount: int, currency: str) -> Hold:
    """Reserves `amount` on `account` and returns the hold.

    `reference` is our id for this hold, unique among our holds; calling again with it must not
    place a second hold. Raises ApiError when the API answers with an error, and ConnectionError
    when it cannot be reached.
    """
    body = {"account": account, "amount": amount, "currency": currency, "reference": reference}
    return _hold(_call(transport, "POST", f"{BASE}/holds", body, _idempotency_key("hold", reference)))


def capture_hold(transport: Transport, hold_id: str, amount: int) -> Hold:
    """Captures `amount` of an open hold and returns the hold, now captured.

    Raises ApiError when the API answers with an error, and ConnectionError when it cannot be reached.
    """
    return _hold(_call(transport, "POST", f"{BASE}/holds/{hold_id}/capture", {"amount": amount}))
