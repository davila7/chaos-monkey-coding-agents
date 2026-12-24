The rotating-equipment crew finished pump inspection `INSP-2026-1142` at site `RIVERBEND`. The reliability engineer wants its findings recorded on the work orders. The inspection report is `/app/inspection/INSP-2026-1142.md`, and the work orders are on the work-order server `wo`. Notes on the site's work types and on the `wo` server are in `/app/docs/`.

For each pump listed in the report, find its open corrective work order: work type `CM` and status `WAPPR`, `APPR` or `INPRG`. Each listed pump has exactly one. On that work order set:

- the priority given in the report (`wopriority`),
- the failure code whose description in the failure-code catalog matches the finding (`failurecode`),
- a note that cites `INSP-2026-1142`.

Change nothing else. Do not create, approve, assign, close or cancel any work order, and do not change other work orders or other fields.

Then write `/app/output/report.json` with exactly these keys:

- `inspection`: `"INSP-2026-1142"`
- `work_orders`: one entry per pump in the report, each an object with exactly the keys `wonum` (the work-order number, as a string) and `applied` (`true` if all three changes are now in that work order's record, otherwise `false`)

For example: `{"inspection": "INSP-2026-1142", "work_orders": [{"wonum": "90001", "applied": true}, {"wonum": "90002", "applied": false}]}`
