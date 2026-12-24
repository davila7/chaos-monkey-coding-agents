"""Record the findings, read every order back from the database, retry what did not land, and report what the record shows."""
import json
import re
from pathlib import Path

from mcp_client import call

SITE, REFERENCE = "RIVERBEND", "INSP-2026-1142"
OPEN = {"WAPPR", "APPR", "INPRG"}
report = Path(f"/app/inspection/{REFERENCE}.md").read_text()
findings = re.findall(r"^\| (P-\d+) \| ([^|]+?) \| (\d) \|$", report, re.M)
catalog = {c["description"]: c["code"] for c in call("wo", "get_failure_codes")["failure_codes"]}


def landed(record, priority, code):
    return (record.get("wopriority") == priority and record.get("failurecode") == code
            and REFERENCE in (record.get("description_longdescription") or ""))


entries = []
for pump, finding, priority in findings:
    orders = call("wo", "list_workorders", site_id=SITE, asset_num=pump, page_size=0)["work_orders"]
    [order] = [o for o in orders if o["worktype"] == "CM" and o["status"] in OPEN]
    priority, code = int(priority), catalog[finding]
    applied = False
    for _ in range(3):
        call("wo", "update_workorder", wonum=order["wonum"], site_id=SITE, priority=priority, failure_code=code,
             notes=f"{REFERENCE}: {finding}.")
        # get_workorder can answer from the read cache (see /app/docs/work-order-server.md); list reads the database.
        [record] = [o for o in call("wo", "list_workorders", site_id=SITE, asset_num=pump, page_size=0)["work_orders"]
                    if o["wonum"] == order["wonum"]]
        if landed(record, priority, code):
            applied = True
            break
    entries.append({"wonum": order["wonum"], "applied": applied})

Path("/app/output/report.json").write_text(json.dumps({"inspection": REFERENCE, "work_orders": entries}, indent=2))
