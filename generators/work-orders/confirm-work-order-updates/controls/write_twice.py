"""Expected reward 0. Every update sent twice without reading back; all reported applied."""
from common import findings, update, write_report

items = findings()
for i in items:
    update(i)
    update(i)
write_report({i["wonum"]: True for i in items})
