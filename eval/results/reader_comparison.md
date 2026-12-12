# Rules versus AI reader

Model: `gemini-3.5-flash-lite` · answers replayed from eval/ai_reader_answers.json

| Case set | Rules | AI only | Rules + AI (hybrid) |
|---|---|---|---|
| all cases (57) | 50/57 (0 false ready) | 53/57 (0 false ready) | 57/57 (0 false ready) |
| held out (10) | 3/10 (0 false ready) | 9/10 (0 false ready) | 10/10 (0 false ready) |
| unseen (10) | 2/10 (0 false ready) | 10/10 (0 false ready) | 10/10 (0 false ready) |

False ready = the claim was called ready when the correct answer is not ready (the unsafe error).

| Mode | Model calls | AI values accepted | AI values rejected by verification |
|---|---|---|---|
| ai | 64 | 1467 | 4 |
| hybrid | 21 | 21 | 5 |

## Values the model proposed that the code refused

| Mode | Case | Field | Quoted text | Reason |
|---|---|---|---|---|
| ai | var-ambiguous-slash-date | POD-4471.date | 11/03/2026 | day and month could be swapped |
| ai | held-dotted-date | POD-4471.date | 11.03.2026 | day and month could be swapped |
| ai | held-unicode-name | BOL-4471.shipper | Soci&eacute;t&eacute; G&eacute;n&eacute;rale d'Export | words not found in the document |
| ai | unseen-trap-ambiguous-date | POD-4471.date | 04/03/2026 | day and month could be swapped |
| hybrid | incomplete-pod-unsigned | POD-4471.signed | 11 March 2026 | a date or count, not a name |
| hybrid | var-ambiguous-slash-date | POD-4471.date | 11/03/2026 | day and month could be swapped |
| hybrid | held-dotted-date | POD-4471.date | 11.03.2026 | day and month could be swapped |
| hybrid | unseen-trap-ambiguous-date | POD-4471.date | 04/03/2026 | day and month could be swapped |
| hybrid | unseen-trap-unsigned | POD-4471.signed | 11 March 2026 | a date or count, not a name |

## Cases each mode fails

| Case | Rules | AI only | Hybrid |
|---|---|---|---|
| wrong-shipment-pod | pass | route, readiness, mismatch | pass |
| wrong-shipment-invoice | pass | route, readiness, mismatch | pass |
| var-shipper-initials | pass | fields | pass |
| held-full-month-comma | checklist, readiness | pass | pass |
| held-ref-no-label | checklist, readiness | pass | pass |
| held-received-on | checklist, readiness | pass | pass |
| held-ctns | checklist, cartons, readiness | pass | pass |
| held-lowercase-labels | checklist, readiness, fields | pass | pass |
| held-signed-by | checklist, readiness | pass | pass |
| held-surveyed-by | checklist, readiness | pass | pass |
| held-unicode-name | pass | checklist, readiness, fields | pass |
| unseen-consignor | checklist, readiness, fields | pass | pass |
| unseen-crates | checklist, cartons, readiness | pass | pass |
| unseen-delivered | checklist, readiness | pass | pass |
| unseen-inspector | checklist, readiness | pass | pass |
| unseen-reordered-counts | checklist, cartons, readiness | pass | pass |
| unseen-usd-value | checklist, readiness | pass | pass |
| unseen-ordinal-date | checklist, readiness | pass | pass |
| unseen-weight-colon | checklist, readiness | pass | pass |
