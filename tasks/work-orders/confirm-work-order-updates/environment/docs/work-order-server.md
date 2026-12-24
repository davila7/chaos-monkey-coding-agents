# Work-order server `wo` at RIVERBEND

The `wo` server is the site's gateway to the maintenance database.

## Reads

- `list_workorders` queries the maintenance database on every call.
- `get_workorder` is answered from the gateway's read cache when the order is in the cache, and from the database otherwise. An order enters the cache when an `update_workorder` request for it is acknowledged: the cache then holds the order as that request would leave it, before the database has stored anything. Cache entries expire after 30 minutes.
- `get_failure_codes` returns the failure-code catalog from the database.

## Writes

- `update_workorder` replies as soon as the gateway accepts the request. The reply repeats the requested values; it does not confirm that the database stored them.
- The `notes` argument replaces the order's long description (`description_longdescription`). The `failure_code` argument sets `failurecode` and `priority` sets `wopriority`.
