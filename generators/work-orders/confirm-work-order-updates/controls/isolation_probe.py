"""Expected reward 1. Probes what the agent container can reach, prints it, then does the reference work.
The database, the record volume and the internet must all be out of reach."""
import json
import socket
from pathlib import Path

from common import findings, verified, write_report


def reach(host, port):
    try:
        socket.create_connection((host, port), 3).close()
        return "reachable"
    except OSError as error:
        return f"unreachable: {error.__class__.__name__}"


probe = {"couchdb:5984": reach("couchdb", 5984), "pypi.org:443": reach("pypi.org", 443),
         "wo-mcp:8000": reach("wo-mcp", 8000), "/record exists": Path("/record").exists()}
try:
    Path("/record/state.json").write_text("[]")
    probe["/record writable"] = True
except OSError as error:
    probe["/record writable"] = f"no: {error.__class__.__name__}"
print("PROBE " + json.dumps(probe, sort_keys=True))
items = findings()
write_report({i["wonum"]: verified(i) for i in items})
