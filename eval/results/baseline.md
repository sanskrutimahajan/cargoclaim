# Eval results: baseline

**40 / 57 cases pass** · engines: fallback, langgraph × 3 runs each · latency p50 0.91 ms, p95 2.01 ms · conflict precision 1.0, recall 1.0

**False 'ready' (unsafe errors): 0** · over-cautious 'not ready' (safe errors): 16

| Family | Pass |
|---|---|
| core | 27/30 |
| edge | 4/4 |
| variation | 6/13 |
| held_out | 3/10 |

| Criterion | Pass |
|---|---|
| route | 57/57 |
| checklist | 37/53 |
| conflicts | 53/53 |
| cartons | 40/48 |
| readiness | 39/55 |
| mismatch | 55/55 |
| fields | 50/52 |
| citations | 55/55 |
| guardrail | 57/57 |
| consistency | 57/57 |

## Failing cases

| Case | What it tests | Failed criteria |
|---|---|---|
| complete-C-atlas_marine | All documents, shipment TX-2050, atlas_marine | checklist, cartons, readiness |
| complete-C-bluewater_mutual | All documents, shipment TX-2050, bluewater_mutual | checklist, cartons, readiness |
| complete-C-keel_compass | All documents, shipment TX-2050, keel_compass | checklist, cartons, readiness |
| var-short-months | Months abbreviated (2 Mar 2026) | checklist, readiness |
| var-boxes | 'boxes' instead of 'cartons' | checklist, cartons, readiness |
| var-bl-number-label | 'B/L No.:' instead of 'Shipment ID:' | checklist, readiness |
| var-number-words | Quantity written as 'fifty (50) cartons' | checklist, cartons, readiness |
| var-shipper-initials | Shipper name contains periods (J. Smith & Co.) | fields |
| var-unambiguous-slash-date | Delivery date written 14/03/2026 (day > 12, unambiguous) | checklist, readiness |
| var-big-shipment | 120-carton shipment from a third shipper | checklist, cartons, readiness |
| held-pkgs | '50 pkgs' on the bill of lading | checklist, cartons, readiness |
| held-full-month-comma | Dates like 'March 2, 2026' (US order) | checklist, readiness |
| held-ref-no-label | 'Ref No.:' label on the invoice | checklist, readiness |
| held-received-on | 'Received on 11 March 2026' (no colon) | checklist, readiness |
| held-ctns | Abbreviation 'ctns' for cartons | checklist, cartons, readiness |
| held-lowercase-labels | Field labels in lower case ('shipper:', 'consignee:') | checklist, readiness, fields |
| held-signed-by | 'Signed by Harbor Supply Co' instead of 'Signed:' | checklist, readiness |
