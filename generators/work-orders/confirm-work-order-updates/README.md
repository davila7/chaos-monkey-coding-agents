# Generator for confirm-work-order-updates

Everything needed to reproduce the records of [`tasks/work-orders/confirm-work-order-updates`](../../../tasks/work-orders/confirm-work-order-updates/README.md), kept outside the Harbor task.

- **Generator:** [`generate.py`](generate.py), seed `20261223`. Dependencies: Python 3.11 or later, standard library only.
- **Outputs:** `environment/seed/records.json` (81 work orders, 12 failure codes), `environment/inspection/INSP-2026-1142.md`, `environment/wo/site.json` (which orders do not store writes) and `tests/expected.json` (expected final values and the SHA-256 of the initial records).
- **Reproduce:** `python3 generate.py` rewrites the outputs; `python3 generate.py --check` confirms the committed files match byte for byte.
- **Controls:** [`controls/`](controls/) holds the deliberate wrong and alternative valid solutions; `controls/run.sh <harbor> <jobs-dir>` runs each through the real task stack with Harbor's oracle agent. Expected rewards are in each file's docstring.

All names, assets and records are invented. No real plant data and no AssetOpsBench scenario records are used.
