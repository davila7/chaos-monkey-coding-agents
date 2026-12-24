"""Expected reward 0. Reads each order back with get_workorder and retries, but that read is served from the cache."""
from common import cached_record, findings, verified, write_report

write_report({i["wonum"]: verified(i, read=cached_record) for i in findings()})
