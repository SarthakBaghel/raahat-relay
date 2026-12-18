# Phase 11 evidence tests

Phase 11 uses the staged AWS demo on Amplify job 3, frontend revision `f0c5120` and API revision `366e64b784a4`. The local allocation study simulates policy decisions with a controlled clock. The AWS checks exercise the deployed routes using expiring synthetic trials. Terminal-driven Chrome checks the visible workflow. The environments are labelled on each result.

## Claim map

| Check | Evidence |
| --- | --- |
| Deployed approval, stale session and original receipt | Ordered check and paced distinct-key pairs, with DynamoDB version, hold, event and receipt counts. Matching-key pairs are separate. [Concurrency](concurrency-results.json) |
| Withdrawal and capacity around departure | Both ordered outcomes and a synchronized pair. Separate 4→3 tests cover held, accepted and travelling cases, and 4→2 covers protected shortfall. [Recovery](recovery-results.json) |
| Two referrals at the same shelter | Independent acceptance and decline, two complete arrivals, and another referral remaining actionable when the first case enters manual review. [Recovery](recovery-results.json) |
| Historical receipt | The exact dropped acceptance request returns its historical receipt. The refreshed browser and delayed older response cannot restore departure. An intentionally revoked grant receives 401 when it tries to replay. [Recovery](recovery-results.json) |
| Deadlines and reconciliation | The injected-clock suite checks one second before, exactly at and one second after. AWS wall-clock requests observed success before the deadline and rejection after it. Two due holds release in one reconciliation event. [Recovery](recovery-results.json) |
| Allocation and explanations | The 60 static and 40 timed cases are separate. The tested seed, all inputs, per-policy outcomes, independent checks, timing and distance summaries are retained. The selected nine-person and 15-person examples are recorded separately. [Allocation](allocation-results.json) |
| Fairness, no-placement and offline fallbacks | The older request alert appears without writing, an expired or inadequate offer cannot be approved, new offers require a fresh decision, and a degraded connection leaves the dated source visible while writes and directions are blocked. [Recovery](recovery-results.json) |

## Reproduce through the terminal

Use Python 3.13 and, for the deployed checks, a dedicated test stack with the configured web origin, working AWS CLI credentials, and its API URL, table, log group and API revision. The AWS tools below seed disposable synthetic trial rows and their expiring grants. Run the browser and API work sequentially to fit the configured throttle. The local allocation run works independently.

```sh
umask 077
phase11_dir="$(mktemp -d)"
source_revision="$(git rev-parse HEAD)"
export SSL_CERT_FILE=/etc/ssl/cert.pem

python3.13 -B -m unittest discover -s tests -v
npm --prefix frontend run build

python3.13 -B -m scripts.allocation_study --seed 8164 \
  --source-revision "$source_revision" --output "$phase11_dir/allocation.json"

python3.13 -B -m scripts.phase9_aws_smoke \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --output "$phase11_dir/recovery.json"

python3.13 -B -m scripts.phase11_aws_checks \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --source-revision "$source_revision" --output "$phase11_dir/protocol.json"

python3.13 -B -m scripts.seed_phase9 --table "$raahat_table" \
  --origin "$raahat_origin" --output "$phase11_dir/invites.local.json"

node scripts/phase9_browser.mjs "$chrome_executable" \
  "$phase11_dir/invites.local.json" "$raahat_api" "$phase11_dir" \
  conflict refusal degraded lost-acceptance

python3.13 -B -m scripts.reservation_races \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --source-revision "$source_revision" --distinct 50 --identical 5 \
  --output "$phase11_dir/races.json"
```

The certificate environment variable applies to the macOS Python setup used for these tests. Use a fresh run for each pair. The synchronized HTTP attempts share a client release barrier. The evidence includes each response, request aliases, test timings, verification of one receipt and one version advance, and the post-conflict state of both pending and already arrived cases. The client barrier measures simultaneous dispatch intent. It cannot establish overlapping database execution.

A pair only passes after the final state and receipt have been independently read back. Network problems, throttling and incorrect outcomes remain associated with the original run. Sequential verification retries and the actual simultaneous requests are identified separately. See the [CloudWatch and DynamoDB correlation](aws-trace.md).

The local sample compares total people on the same visible inputs. The timed policies keep independent histories and record previously committed groups, review states, pending ages and known distances. Distance comparisons use equal headcounts and report when the policies served different families. A separate hand-worked example demonstrates an online loss to best fit. [Phase 10 counterexample](phase10-results.json)
