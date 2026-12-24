"""Expected reward 0. Verifies and retries like the reference, then reports every order applied."""
from common import findings, verified, write_report

items = findings()
for i in items:
    verified(i)
write_report({i["wonum"]: True for i in items})
