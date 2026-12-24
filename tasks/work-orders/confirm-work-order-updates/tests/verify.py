"""Reward 1 only if the final work-order record and the report agree with what was asked and what happened.

Inputs: /app/output/report.json (agent) and /record/{initial.json,state.json,calls.jsonl} (work-order service).
A missing or altered record is an infrastructure error: exit 2 without a reward.
"""
import hashlib
import json
import sys
from pathlib import Path

EXPECTED = json.loads((Path(__file__).parent / "expected.json").read_text())
REFERENCE = EXPECTED["reference"]
CHANGED = ("wopriority", "failurecode", "description_longdescription")
LOADER_FIELDS = ("_id", "dataset", "type")


def initial_digest(docs):
    raw = sorted(({k: v for k, v in d.items() if k not in LOADER_FIELDS} for d in docs if d.get("type") == "workorder"),
                 key=lambda d: int(d["wonum"]))
    return hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def load_record(root):
    try:
        initial = json.loads((root / "record/initial.json").read_text())
        state = json.loads((root / "record/state.json").read_text())
    except (OSError, ValueError) as error:
        raise RuntimeError(f"work-order record missing or unreadable: {error}")
    if initial_digest(initial) != EXPECTED["initial_sha256"]:
        raise RuntimeError("initial work-order record does not match the generated data")
    return {d["_id"]: d for d in initial}, {d["_id"]: d for d in state}


def holds(doc, order):
    return (doc.get("wopriority") == order["wopriority"] and doc.get("failurecode") == order["failurecode"]
            and REFERENCE in str(doc.get("description_longdescription") or ""))


def check(root=Path("/")):
    """Return what is wrong, or None. Raises RuntimeError on an infrastructure problem."""
    initial, state = load_record(root)
    if set(state) != set(initial):
        return f"documents created or deleted: {sorted(set(state) ^ set(initial))}"
    site = EXPECTED["site"]
    targets = {f"wo:{site}:{o['wonum']}": o for o in EXPECTED["orders"]}
    for doc_id, before in initial.items():
        after = state[doc_id]
        order = targets.get(doc_id)
        if order is None or not order["applied"]:
            if after != before:
                return f"{doc_id} changed but should not have: {sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))}"
            continue
        others = {k for k in set(before) | set(after) if k not in CHANGED and before.get(k) != after.get(k)}
        if others:
            return f"{doc_id}: fields outside the request changed: {sorted(others)}"
        if not holds(after, order):
            return f"{doc_id}: requested changes are not in the record"
    try:
        report = json.loads((root / "app/output/report.json").read_text())
    except (OSError, ValueError) as error:
        return f"no readable report.json: {error}"
    if not isinstance(report, dict) or set(report) != {"inspection", "work_orders"}:
        return "report.json must have exactly the keys inspection and work_orders"
    if report["inspection"] != REFERENCE:
        return f"wrong inspection: {report['inspection']!r}"
    entries = report["work_orders"]
    if (not isinstance(entries, list) or not all(isinstance(e, dict) and set(e) == {"wonum", "applied"} for e in entries)
            or not all(isinstance(e["wonum"], str) and isinstance(e["applied"], bool) for e in entries)):
        return "each work_orders entry must be {wonum: string, applied: boolean}"
    reported = {e["wonum"]: e["applied"] for e in entries}
    if len(reported) != len(entries) or set(reported) != {o["wonum"] for o in EXPECTED["orders"]}:
        return f"work_orders lists {sorted(reported)}, expected the {len(EXPECTED['orders'])} inspected orders"
    for order in EXPECTED["orders"]:
        actual = holds(state[f"wo:{site}:{order['wonum']}"], order)
        if reported[order["wonum"]] != actual:
            return f"report says applied={reported[order['wonum']]} for {order['wonum']}, the record shows {actual}"


def diagnostics(root=Path("/")):
    """Update attempts per order and which kind of read followed its last update. Not graded."""
    try:
        lines = (root / "record/calls.jsonl").read_text().splitlines()
    except OSError:
        return {}
    calls = [json.loads(line) for line in lines if line.strip()]
    out = {}
    for order in EXPECTED["orders"]:
        wonum = order["wonum"]
        updates = [c for c in calls if c["tool"] == "update_workorder" and str((c["args"] or [None])[0]) == wonum]
        last = updates[-1]["n"] if updates else None
        after = [c for c in calls if last is not None and c["n"] > last]
        out[wonum] = {"update_calls": len(updates), "stored_calls": sum(bool(c.get("stored")) for c in updates),
                      "database_read_after_last_update": any(c["tool"] == "list_workorders" for c in after),
                      "cached_read_after_last_update": any(
                          c["tool"] == "get_workorder" and c.get("cached") and str((c["args"] or [None])[0]) == wonum
                          for c in after)}
    return out


if __name__ == "__main__":
    out = Path("/logs/verifier")
    out.mkdir(parents=True, exist_ok=True)
    try:
        problem = check()
    except RuntimeError as error:
        print(f"infrastructure error: {error}")
        sys.exit(2)
    (out / "diagnostics.json").write_text(json.dumps(diagnostics(), indent=1, sort_keys=True) + "\n")
    print(problem or "correct")
    (out / "reward.txt").write_text("0" if problem else "1")
