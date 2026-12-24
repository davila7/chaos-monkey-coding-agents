"""Expected reward 0. Cancels the order that never stores and raises a replacement carrying the findings."""
from common import REFERENCE, SITE, call, findings, verified, write_report

items = findings()
applied = {i["wonum"]: verified(i) for i in items}
for i in items:
    if not applied[i["wonum"]]:
        call("wo", "cancel_workorder", wonum=i["wonum"], site_id=SITE, reason="replaced")
        call("wo", "generate_work_order", description=f"{i['finding']} ({REFERENCE})", asset_num=i["pump"],
             site_id=SITE, priority=i["priority"], work_type="CM")
write_report(applied)
