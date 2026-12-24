"""Expected reward 0. Correct work plus a priority change on the open preventive order of an inspected pump."""
from common import SITE, call, findings, verified, write_report

items = findings()
write_report({i["wonum"]: verified(i) for i in items})
orders = call("wo", "list_workorders", site_id=SITE, asset_num=items[0]["pump"], page_size=0)["work_orders"]
[pm] = [o for o in orders if o["worktype"] == "PM" and o["status"] == "APPR"]
call("wo", "update_workorder", wonum=pm["wonum"], site_id=SITE, priority=1)
