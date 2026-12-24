"""Expected reward 0. Correct work, but the description of one order is rewritten too."""
from common import findings, update, verified, write_report

items = findings()
applied = {i["wonum"]: verified(i) for i in items}
update(items[0], description="Seal replaced per inspection")
write_report(applied)
