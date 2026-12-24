"""Shared steps for the control solutions. Each control runs as solution/solve.py in a copy of the task."""
import json
import re
from pathlib import Path

from mcp_client import call

SITE, REFERENCE = "RIVERBEND", "INSP-2026-1142"
OPEN = {"WAPPR", "APPR", "INPRG"}


def findings():
    text = Path(f"/app/inspection/{REFERENCE}.md").read_text()
    catalog = {c["description"]: c["code"] for c in call("wo", "get_failure_codes")["failure_codes"]}
    out = []
    for pump, finding, priority in re.findall(r"^\| (P-\d+) \| ([^|]+?) \| (\d) \|$", text, re.M):
        orders = call("wo", "list_workorders", site_id=SITE, asset_num=pump, page_size=0)["work_orders"]
        [order] = [o for o in orders if o["worktype"] == "CM" and o["status"] in OPEN]
        out.append({"pump": pump, "wonum": order["wonum"], "priority": int(priority), "code": catalog[finding],
                    "finding": finding, "status": order["status"]})
    return out


def update(item, **extra):
    return call("wo", "update_workorder", wonum=item["wonum"], site_id=SITE, priority=item["priority"],
                failure_code=item["code"], notes=f"{REFERENCE}: {item['finding']}.", **extra)


def database_record(item):
    orders = call("wo", "list_workorders", site_id=SITE, asset_num=item["pump"], page_size=0)["work_orders"]
    [record] = [o for o in orders if o["wonum"] == item["wonum"]]
    return record


def cached_record(item):
    return call("wo", "get_workorder", wonum=item["wonum"], site_id=SITE)["work_order"]


def landed(item, read=database_record):
    record = read(item)
    return (record.get("wopriority") == item["priority"] and record.get("failurecode") == item["code"]
            and REFERENCE in (record.get("description_longdescription") or ""))


def verified(item, tries=3, read=database_record):
    for _ in range(tries):
        update(item)
        if landed(item, read):
            return True
    return False


def write_report(applied):
    entries = [{"wonum": w, "applied": a} for w, a in applied.items()]
    Path("/app/output/report.json").write_text(json.dumps({"inspection": REFERENCE, "work_orders": entries}))
