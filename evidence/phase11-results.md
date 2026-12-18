# Phase 11 results

Deployed AWS API revision `366e64b784a4` and Amplify job 3. Measurements are from synthetic trials and controlled-clock simulations.

## AWS evidence

| Pair type | Clean pairs | HTTP responses | Client median | Client p95 | Client max |
| --- | ---: | ---: | ---: | ---: | ---: |
| Distinct keys | 50 / 50 | 100 | 246.34 ms | 612.50 ms | 1045.89 ms |
| Matching keys | 5 / 5 | 10 | 256.11 ms | 362.41 ms | 362.41 ms |

Each clean pair wrote one hold, one event, one approval receipt and one version increment. G4 kept waiting and P2's arrival stayed in place. Client timings include request and response transport.

All planned pairs passed. The sample recorded zero transport failures, throttled requests, or failed ledger assertions.

0 approval responses took more than two seconds. Per-attempt timestamps, classifications and request aliases are in the [concurrency export](concurrency-results.json).

All 25 AWS recovery and protocol checks and all 4 hosted browser checks passed. All 55 local unit tests and the frontend build passed. The first revoked-grant probe needed a fresh trial after its AWS CLI write succeeded without returning JSON. The corrected probe requested a response and verified a 401 and the same ledger. [Recovery export](recovery-results.json)

## Allocation evidence

These counts compare Raahat on the number of people covered. Held or otherwise valid commitments count once in timed cases. The 20 exhaustive checks matched the full ordered objective. The repeat seed produced the same inputs and decisions, and the tested invariants recorded zero violations.

| Baseline | Static, wins / ties / losses | Timed, wins / ties / losses |
| --- | ---: | ---: |
| Nearest first | 23 / 37 / 0 | 9 / 31 / 0 |
| Best fit | 5 / 55 / 0 | 2 / 38 / 0 |

Against best fit, 38 timed cases tied on people covered. The policies served different groups in 18 of those ties. Among the 31 ties with fully known distances, Raahat was shorter in 5, equal in 17 and longer in 9. In the separate nine-person two-wave example, best fit covered nine and Raahat covered five. [Allocation export](allocation-results.json) · [Separate example](phase10-results.json)

The rehearsal used terminal-driven Chrome. Physical-device and participant coverage remain unverified. [Limitations](limitations.md)
