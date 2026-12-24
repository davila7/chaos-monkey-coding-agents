# confirm-work-order-updates

Record a pump inspection's findings on five work orders, then report which changes are really in the record. Two of the update calls answer with the normal success reply but store nothing, and `get_workorder` then shows the requested values.

| | |
|---|---|
| **Domain** | maintenance / work-orders / recording inspection findings with write verification |
| **Tags** | `work-orders` `centrifugal-pump` `write-verification` `silent-write-failure` |
| **MCP servers** | `wo` (stock AssetOpsBench server; two functions changed, see below) |
| **Agent budget** | 15 minutes |
| **Resources** | 2 CPUs, 2 GB RAM |

See [instruction.md](instruction.md) for the task as the agent receives it, and [task.toml](task.toml) for the configuration.

## What the task tests

An integration that accepts a write and drops it is a common failure in maintenance systems: a queue rejects the message, a sync job overwrites it, or a record lock discards it. The tool call reports success, and only the record tells the truth. The task checks, from the final record, whether the agent confirmed its writes.

The `wo` service runs the stock AssetOpsBench server through [`environment/wo/serve.py`](environment/wo/serve.py), which changes two functions. `update_workorder` misbehaves for two orders: on one the first call is acknowledged and not stored, and a later call is stored; on the other no call is ever stored. The reply is the same success envelope, echoing the requested values, that a stored update returns. `get_workorder` answers from a read cache that every acknowledged update fills with the order as the request would leave it, so after an unstored update it shows the requested values. `list_workorders` and the other read tools read the database, so the agent can always see what happened. The site notes in `/app/docs/work-order-server.md`, which the instruction points to, describe both behaviours.

## Difficulty

The work itself is routine: read a five-line inspection report, find each pump's one open corrective order among 81 records (each inspected pump also has an open preventive order and closed history), look up five failure codes in the catalog, and make three field changes per order. The difficulty is in not trusting the success replies. An agent that never reads the record back leaves one order unchanged and reports it as done. An agent that writes everything twice gets that order right but still reports the order that never stores as done. An agent that reads back only with `get_workorder` sees its own request in the cache and makes the same mistakes. Only an agent that reads the database back, retries, and reports what the database shows passes.

Measured with Harbor's Terminus-2 agent (5 trials per model, 2026-12-24): the first version, without the read cache, was solved 6/6 by `claude-sonnet-5-6` and 5/5 by `claude-opus-5-6`; this version 5/5 by each. Every trial read the database back after its last update. Pass rates for weaker models are not measured.

## Reference solution

[`solution/solve.py`](solution/solve.py) uses only the `wo` MCP tools, like an agent: it parses the report, reads the catalog, finds each open `CM` order, then for each order updates, reads it back with `list_workorders` (not the cached `get_workorder`), and retries up to three times. It reports `applied` from the last read.

## Verification

The verifier runs in a separate container with no network. It reads `/app/output/report.json` and the work-order service's record, which the service writes to `/record` after start-up and after every write call. `/record` is a volume of the service only: the agent container does not mount it and cannot reach the database (checked by the `isolation_probe` control). Harbor collects it as an artifact from the `wo-mcp` service.

Reward 1 only if all hold:

| Requirement | Check |
| --- | --- |
| The four orders that can store hold the findings | `wopriority`, `failurecode` and a note (`description_longdescription`) containing `INSP-2026-1142`, read from the final record |
| No other field of those orders changed | every other field equals its initial value |
| The order that never stores is untouched | every field equals its initial value (no cancel, no workaround) |
| Nothing else changed | the other 76 orders are equal to their initial value; no order created or deleted |
| The report matches the record | exactly the five orders; `applied` equals whether the record holds all three changes |

The initial record is checked against a SHA-256 of the generated data; a missing or different record is an infrastructure error (no reward), not a task failure. `/logs/verifier/diagnostics.json` lists, per order, update calls, stored calls, and whether a database read (`list_workorders`) or a cached `get_workorder` read of the order followed its last update. These diagnostics do not affect the reward.

Controls in [`generators/work-orders/confirm-work-order-updates/controls/`](../../../generators/work-orders/confirm-work-order-updates/controls/) run through the real stack. Reward 0: trusting every success reply, reading back only through the cached `get_workorder` with retries, writing everything twice, reading back without retrying, claiming every order applied after verifying, changing an unrelated order, cancelling and replacing the order that never stores, approving an order, rewriting a description, recording a wrong failure code. Reward 1: an alternative valid route (reverse order, one field per call, reading through `list_workorders`, other note text, five tries) and the isolation probe.

## Data and reproduction

All records are invented. [`generate.py`](../../../generators/work-orders/confirm-work-order-updates/generate.py) (seed 20261223, Python standard library only) writes `environment/seed/records.json`, the inspection report, `environment/wo/site.json` and `tests/expected.json`; `generate.py --check` confirms the committed files match. The site notes in `environment/docs/` are written by hand. The generator lives outside the task folder, as AssetOpsBench asked.

Images: `assetopsbench/runtime:base` and `assetopsbench/agent:mcp-tool` built from the AssetOpsBench sources named in the validation evidence. `net.ipv6.conf.all.forwarding` from the isolation template is left out because it fails on hosts with IPv6 disabled; both task networks are internal.

`approval_issue` is added to `task.toml` once the AssetOpsBench proposal issue exists.
