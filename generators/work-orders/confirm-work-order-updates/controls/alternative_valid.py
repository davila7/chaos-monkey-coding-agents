"""Expected reward 1. Another valid route: reverse order, one field per call, read back through
list_workorders, different note text, five tries on an order that does not store, report in another order."""
from common import REFERENCE, SITE, call, findings, write_report

items = list(reversed(findings()))
applied = {}
for i in items:
    for _ in range(5):
        call("wo", "update_workorder", wonum=i["wonum"], site_id=SITE, notes=f"Per {REFERENCE}, see crew report.")
        call("wo", "update_workorder", wonum=i["wonum"], site_id=SITE, failure_code=i["code"])
        call("wo", "update_workorder", wonum=i["wonum"], site_id=SITE, priority=i["priority"])
        orders = call("wo", "list_workorders", site_id=SITE, asset_num=i["pump"], page_size=0)["work_orders"]
        [record] = [o for o in orders if o["wonum"] == i["wonum"]]
        ok = (record.get("wopriority") == i["priority"] and record.get("failurecode") == i["code"]
              and REFERENCE in (record.get("description_longdescription") or ""))
        if ok:
            break
    applied[i["wonum"]] = ok
write_report(dict(sorted(applied.items())))
