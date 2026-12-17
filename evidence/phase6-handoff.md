# Phase 6 handoff and deadline verification

The assigned caretaker can accept, decline, confirm arrival or report refusal. The submitting volunteer or coordinator can request departure or cancel before departure. Each action is scoped to the current referral. The board version and durable receipt share the same transaction. A retained receipt describes the action at its original version. The current board controls what can happen next.

Withdrawal reopens unstarted referrals and places travelling referrals in manual review with their capacity protected. A reduced offer reopens unstarted groups if the new total cannot cover them. If the new total falls below protected commitments, the affected travelling referrals enter review. The site exposes the shortfall and blocks new holds. Arrivals and groups at other sites remain intact. A refused intake blocks new holds at that site while the affected family is in review. Each per-family decline remains attached to its current offer. A later decline at a different shelter preserves the earlier exclusion until that shelter issues a new offer.

## Reproduce

Run the local suite to inject an isolated clock and verify both acceptance and departure one second before, exactly at, and one second after both deadlines.

```sh
python3.13 -B -m unittest discover -s tests -v
```

For the deployed smoke test, read the API URL, table name and log group from the SAM stack outputs. Use the revision reported by health and a matching allowed frontend origin. On macOS, set `SSL_CERT_FILE=/etc/ssl/cert.pem` if the Python trust store requires it.

```sh
raahat_test_dir="$(mktemp -d)"
python3.13 -B -m scripts.phase6_aws_smoke \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --profile "$raahat_profile" --region "$raahat_region" \
  --output "$raahat_test_dir/phase6.json"
```

The live test creates a complete synthetic referral through the API and verifies the ordered ledger and request trace. It also tests both withdrawal orders, the two walk-in branches, a fresh replacement referral, a targeted refusal, repeated declines, and cancellation. Eight separate seeded fixtures compare actual server times before and after the offer and hold boundaries. The precise equality checks run locally through the same route handlers. The deployed test uses wall-clock time and verifies that every late write records expiry cleanup alone.

## Recorded verification

The deployed journey recorded one four-person arrival in six ordered events. Usable capacity stayed at zero from hold through arrival. An identical arrival retry recovered the original receipt. Early departure, premature and duplicate arrival, stale referral IDs and another site's caretaker were rejected. History pagination and role denials passed.

All four pre-deadline cases succeeded on AWS. All four post-deadline cases returned HTTP 409 with the applicable hold or offer reason. The 12 local route boundary checks included exact equality. The live tests also covered independent family decisions, refusal, cancellation, withdrawal and reduction, a replacement with fresh acceptance and continued review for a travelling family. A decline at a second site preserved the first site's exclusion. All 52 local tests passed, and the Phase 4 and Phase 5 deployed smoke suites passed on the final revision. [Recorded results](phase6-handoff-results.json)
