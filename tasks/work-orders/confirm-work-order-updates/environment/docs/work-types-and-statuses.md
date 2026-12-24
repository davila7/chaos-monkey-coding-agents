# Work types, statuses and priorities at RIVERBEND

## Work types

- `CM`: corrective maintenance, raised when equipment shows a defect.
- `PM`: preventive maintenance, raised by the maintenance plan.

## Statuses

- `WAPPR`: waiting for approval.
- `APPR`: approved, not started.
- `INPRG`: in progress.
- `COMP`: work completed, waiting for closure.
- `CLOSE`: closed.
- `CAN`: cancelled.

An order is open while its status is `WAPPR`, `APPR` or `INPRG`.

## Priorities

`wopriority` runs from 1 (most urgent) to 4 (least urgent).
