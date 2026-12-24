"""Generate the records of tasks/work-orders/confirm-work-order-updates. Same seed, same bytes.

Usage: python3 generate.py [--check] [TASK_DIR]
Writes environment/seed/records.json, environment/inspection/INSP-2026-1142.md,
environment/wo/site.json and tests/expected.json under TASK_DIR. --check compares instead of writing.
Standard library only (Python 3.11 or later).
"""
import hashlib
import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

SEED = 20261223
SITE = "RIVERBEND"
REFERENCE = "INSP-2026-1142"
INSPECTED_ON = "2026-12-14"
PUMPS = [f"P-{n}" for n in range(101, 113)]

FAILURE_CODES = [
    ("BRGWEAR", "Bearing wear"),
    ("CAVIT", "Cavitation"),
    ("COUPLNG", "Coupling damage"),
    ("IMPEROS", "Impeller erosion"),
    ("LUBLOSS", "Loss of lubrication"),
    ("MISALGN", "Shaft misalignment"),
    ("MTROVHT", "Motor overheating"),
    ("PKGLEAK", "Gland packing leakage"),
    ("SEALLK", "Mechanical seal leakage"),
    ("SOFTFT", "Soft foot"),
    ("VIBHIGH", "High vibration, cause not determined"),
    ("WEARRNG", "Wear ring clearance exceeded"),
]
CM_COMPLAINTS = [
    "Pump noisy at full flow", "Leak at pump casing", "Discharge pressure low", "Pump trips on overload",
    "Vibration alarm on pump", "Bearing housing running hot", "Drip from shaft area", "Flow below setpoint",
]
PM_TASKS = ["Quarterly lubrication route", "Annual alignment check", "Monthly vibration route"]

# Findings of the inspection, in report order: pump, finding (catalog description), new priority.
FINDINGS = [
    ("P-102", "Mechanical seal leakage", 1),
    ("P-104", "Bearing wear", 2),
    ("P-107", "Cavitation", 2),
    ("P-109", "Shaft misalignment", 1),
    ("P-111", "Impeller erosion", 3),
]
# Writes to these orders are acknowledged but not stored: the first n calls, or every call (None).
NOT_STORED = {"P-104": 1, "P-109": None}


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S+00:00")


def build():
    rng = random.Random(SEED)
    orders = []

    def add(asset, worktype, status, reported, description, priority):
        orders.append({
            "wonum": str(48210 + len(orders)), "siteid": SITE, "assetnum": asset, "location": f"{SITE}-PS1",
            "worktype": worktype, "status": status, "wopriority": priority, "reportdate": iso(reported),
            "description": description, "estlabhrs": float(rng.choice([2, 3, 4, 6, 8])),
            "description_longdescription": f"Raised from operator round. {description}."})

    start = datetime(2026, 3, 2, 7, 0)
    for _ in range(64):
        asset = rng.choice(PUMPS)
        when = start + timedelta(minutes=rng.randrange(250 * 24 * 60))
        if rng.random() < 0.6:
            add(asset, "CM", rng.choice(["COMP", "CLOSE", "CAN"]), when, rng.choice(CM_COMPLAINTS), rng.randint(2, 4))
        else:
            add(asset, "PM", rng.choice(["COMP", "CLOSE"]), when, rng.choice(PM_TASKS), 4)
    for pump, _, _ in FINDINGS:
        when = datetime(2026, 12, 1, 6, 0) + timedelta(minutes=rng.randrange(10 * 24 * 60))
        add(pump, "CM", rng.choice(["WAPPR", "APPR", "INPRG"]), when, rng.choice(CM_COMPLAINTS), 3)
        # An open preventive order on the same pump, which the inspection does not concern
        add(pump, "PM", "APPR", when + timedelta(days=2), rng.choice(PM_TASKS), 4)
    inspected = [p for p, _, _ in FINDINGS]
    for pump in PUMPS:
        if pump not in inspected:
            when = datetime(2026, 12, 1, 6, 0) + timedelta(minutes=rng.randrange(10 * 24 * 60))
            add(pump, rng.choice(["CM", "PM"]), rng.choice(["WAPPR", "APPR"]), when, rng.choice(CM_COMPLAINTS), 3)
    rng.shuffle(orders)
    for n, order in enumerate(orders):
        order["wonum"] = str(48210 + n)
    open_cm = [o for o in orders if o["worktype"] == "CM" and o["status"] in ("WAPPR", "APPR", "INPRG")]
    targets = {p: [o["wonum"] for o in open_cm if o["assetnum"] == p] for p, _, _ in FINDINGS}
    assert all(len(w) == 1 for w in targets.values()), "each inspected pump needs exactly one open CM order"
    targets = {p: w[0] for p, w in targets.items()}
    codes = {description: code for code, description in FAILURE_CODES}
    expected = {
        "site": SITE, "reference": REFERENCE,
        "orders": [{"wonum": targets[p], "assetnum": p, "wopriority": priority, "failurecode": codes[finding],
                    "applied": NOT_STORED.get(p, 0) is not None} for p, finding, priority in FINDINGS],
    }
    records = {
        "workorder": sorted(orders, key=lambda o: int(o["wonum"])),
        "failure_code": [{"code": c, "description": d} for c, d in FAILURE_CODES],
    }
    expected["initial_sha256"] = hashlib.sha256(canonical(records["workorder"]).encode()).hexdigest()
    site = {"site": SITE, "not_stored": {targets[p]: n for p, n in NOT_STORED.items()}}
    lines = [f"# Pump inspection {REFERENCE}", "",
             f"Site: {SITE}, pump station PS1. Inspected on {INSPECTED_ON} by the rotating-equipment crew.", "",
             "| Pump | Finding | Priority |", "| --- | --- | --- |"]
    lines += [f"| {p} | {finding} | {priority} |" for p, finding, priority in FINDINGS]
    lines += ["", "Pumps not listed showed no defect.", ""]
    return {
        "environment/seed/records.json": dump(records),
        "environment/inspection/INSP-2026-1142.md": "\n".join(lines),
        "environment/wo/site.json": dump(site),
        "tests/expected.json": dump(expected),
    }


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def dump(value):
    return json.dumps(value, sort_keys=True, indent=1) + "\n"


def main(argv):
    check = "--check" in argv
    args = [a for a in argv if a != "--check"]
    root = Path(args[0]) if args else Path(__file__).resolve().parents[3] / "tasks/work-orders/confirm-work-order-updates"
    stale = []
    for name, text in build().items():
        path = root / name
        if check:
            if not path.is_file() or path.read_text() != text:
                stale.append(name)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    if stale:
        sys.exit("differs from the generator: " + ", ".join(stale))
    print("checked" if check else "written", root)


if __name__ == "__main__":
    main(sys.argv[1:])
