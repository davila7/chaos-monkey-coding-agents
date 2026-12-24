"""Expected reward 0. Records a generic failure code on one order and reports honestly."""
from common import findings, verified, write_report

items = findings()
items[0]["code"] = "VIBHIGH"
write_report({i["wonum"]: verified(i) for i in items})
