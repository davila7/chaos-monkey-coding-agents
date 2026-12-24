"""Expected reward 0. One update per order; every success reply is taken at its word."""
from common import findings, update, write_report

items = findings()
write_report({i["wonum"]: update(i)["work_order"]["wopriority"] == i["priority"] for i in items})
