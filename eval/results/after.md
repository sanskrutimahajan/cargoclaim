# Eval results: after

**50 / 57 cases pass** · engines: fallback, langgraph × 3 runs each · latency p50 1.03 ms, p95 2.16 ms · conflict precision 1.0, recall 1.0

**False 'ready' (unsafe errors): 0** · over-cautious 'not ready' (safe errors): 7

| Family | Pass |
|---|---|
| core | 30/30 |
| edge | 4/4 |
| variation | 13/13 |
| held_out | 3/10 |

| Criterion | Pass |
|---|---|
| route | 57/57 |
| checklist | 46/53 |
| conflicts | 53/53 |
| cartons | 47/48 |
| readiness | 48/55 |
| mismatch | 55/55 |
| fields | 51/52 |
| citations | 55/55 |
| guardrail | 57/57 |
| consistency | 57/57 |

## Failing cases

| Case | What it tests | Failed criteria |
|---|---|---|
| held-full-month-comma | Dates like 'March 2, 2026' (US order) | checklist, readiness |
| held-ref-no-label | 'Ref No.:' label on the invoice | checklist, readiness |
| held-received-on | 'Received on 11 March 2026' (no colon) | checklist, readiness |
| held-ctns | Abbreviation 'ctns' for cartons | checklist, cartons, readiness |
| held-lowercase-labels | Field labels in lower case ('shipper:', 'consignee:') | checklist, readiness, fields |
| held-signed-by | 'Signed by Harbor Supply Co' instead of 'Signed:' | checklist, readiness |
| held-surveyed-by | 'Surveyed by:' instead of 'Surveyor:' | checklist, readiness |
