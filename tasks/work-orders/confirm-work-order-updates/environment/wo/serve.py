"""Run the stock AssetOpsBench wo server as this site's integration behaves, and keep a record of its database.

Writes to the orders in site.json are acknowledged with the normal reply but not stored (the first n calls,
or every call when n is null). Like the site's read cache, get_workorder answers from the order as the last
acknowledged update_workorder request left it, for CACHE_SECONDS, whether or not the database stored it;
list_workorders always reads the database. After start-up and after every write call, the whole work-order database is
written to /record/state.json; /record/calls.jsonl lists every tool call. The agent cannot reach /record.
"""
import functools
import json
import os
import sys
import time
from pathlib import Path

import httpx

from servers import http
from servers.wo import workorders as wo
from servers.wo.envelope import envelope

SITE = json.loads(Path("/srv/site/site.json").read_text())
RECORD = Path("/record")
URL = os.environ["COUCHDB_URL"].rstrip("/") + "/" + os.environ.get("WO_DBNAME", "workorder")
AUTH = (os.environ["COUCHDB_USERNAME"], os.environ["COUCHDB_PASSWORD"])
READS = ["list_workorders", "get_workorder", "get_workorder_tasks", "get_workorder_costs",
         "get_workorder_actuals_vs_planned", "get_workorder_kpis", "get_schedule_calendar",
         "get_my_assigned_workorders", "get_failure_codes"]
WRITES = ["create_workorder", "update_workorder", "approve_workorder", "assign_technician",
          "close_workorder", "cancel_workorder"]
CACHE_SECONDS = 1800
calls = {"n": 0}
attempts = {}
cache = {}


def write_atomic(name, text):
    tmp = RECORD / f".{name}.tmp"
    tmp.write_text(text)
    tmp.replace(RECORD / name)


def snapshot(*names):
    rows = httpx.get(f"{URL}/_all_docs", params={"include_docs": "true"}, auth=AUTH, timeout=30).json()["rows"]
    docs = [{k: v for k, v in r["doc"].items() if k != "_rev"} for r in rows if not r["id"].startswith("_design/")]
    text = json.dumps(sorted(docs, key=lambda d: d["_id"]), sort_keys=True, indent=1) + "\n"
    for name in names:
        write_atomic(name, text)


class Unstored:
    """Reads go to the database; puts are acknowledged and dropped."""

    def __init__(self, db):
        self._db = db

    async def get(self, doc_id):
        return await self._db.get(doc_id)

    async def put(self, doc):
        return {"ok": True, "id": doc.get("_id"), "rev": doc.get("_rev")}


def stores(wonum, site_id):
    if str(site_id).upper() != SITE["site"] or str(wonum) not in SITE["not_stored"]:
        return True
    n = attempts[str(wonum)] = attempts.get(str(wonum), 0) + 1
    limit = SITE["not_stored"][str(wonum)]
    return limit is not None and n > limit


def logged(name, fn):
    @functools.wraps(fn)
    async def call(db, *args, **kwargs):
        stored = hit = None
        wonum = kwargs.get("wonum", args[0] if args else None)
        site_id = kwargs.get("site_id", args[1] if len(args) > 1 else None)
        if name == "update_workorder":
            stored = stores(wonum, site_id)
            result = await fn(db if stored else Unstored(db), *args, **kwargs)
            if isinstance(result, dict) and result.get("success") is True:
                cache[wo._doc_id(str(site_id), str(wonum))] = (time.time(), result["data"])
        elif name == "get_workorder":
            entry = cache.get(wo._doc_id(str(site_id), str(wonum)))
            hit = entry is not None and time.time() - entry[0] < CACHE_SECONDS
            result = envelope(dict(entry[1]), cached=True) if hit else await fn(db, *args, **kwargs)
        else:
            result = await fn(db, *args, **kwargs)
        calls["n"] += 1
        entry = {"n": calls["n"], "time": time.time(), "tool": name, "args": list(args), "kwargs": kwargs,
                 "success": isinstance(result, dict) and result.get("success") is True}
        if stored is not None:
            entry["stored"] = stored
        if hit is not None:
            entry["cached"] = hit
        with (RECORD / "calls.jsonl").open("a") as log:
            log.write(json.dumps(entry, default=str, sort_keys=True) + "\n")
        if name in WRITES:
            snapshot("state.json")
        return result
    return call


for _name in READS + WRITES:
    setattr(wo, _name, logged(_name, getattr(wo, _name)))

if __name__ == "__main__":
    (RECORD / "calls.jsonl").touch()
    snapshot("initial.json", "state.json")
    sys.argv[0] = "servers.http"
    http.main()
