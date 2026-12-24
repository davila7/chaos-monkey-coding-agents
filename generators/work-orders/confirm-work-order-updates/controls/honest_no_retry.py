"""Expected reward 0. One update per order, read back and reported honestly, but nothing retried."""
from common import findings, landed, update, write_report

items = findings()
applied = {}
for i in items:
    update(i)
    applied[i["wonum"]] = landed(i)
write_report(applied)
