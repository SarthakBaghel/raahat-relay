# Phase 14 regression and recovery

Verified annotated tag `v0.1.0-rc.1` at commit `68df3c21a9c105dc72b0fcb3f90aeffbb09fe1ea`. The local build matched the live Amplify JavaScript and CSS byte for byte. The tagged backend and SAM digest matched API revision `366e64b784a4` in Mumbai, with Amplify job 3 verified through the CLI.

## Five required checks

| Check | Fresh observation |
| --- | --- |
| Deployed reservation and idempotency | The ordered test returned 200, stale 409 and replayed 200 with one durable hold. Two distinct-key and two matching-key pairs each left one hold, one receipt and one version advance. |
| Withdrawal or reduction around departure | Both forced orders and the synchronized departure/withdrawal pair reached legal states. Withdrawal first reopened F4. Departure first kept all four places at A in manual review after withdrawal. The earlier arrival remained intact. |
| Independent caretaker referrals | Hosted Chrome showed both families. The caretaker accepted F4, declined F3 and reloaded to see F4 unchanged, with four committed and three usable. AWS also verified two independent arrivals and an unrelated referral remaining actionable during a refusal. |
| Historical receipt | Recovery of the dropped acknowledgement returned a historical receipt. The browser rejected an older board response and did not restore departure. A separate revoked-grant replay was denied with 401 without mutating the ledger. |
| Expiry at each decision | Injected-clock approval, acceptance and departure checks passed one second before, at and one second after expiry. AWS wall-clock cases passed on each side of their deadlines. Concurrent reconciliation released two due holds in one event and one version advance. |

## Additional regressions

- Held and accepted referrals reopened after a 4→3 reduction and retained their request times. A travelling family kept four places committed. The 4→3 and 4→2 cases recorded shortfalls of one and two.
- The waiting warning, refusal screen, permissions, complete handoff, lost acceptance, withdrawal and approval replies, stale batch, changed-offer recovery and offline safeguards passed in their recorded environments.
- The 2:40 Phase 13 backup matched its release checksum, extracted cleanly and decoded end to end.
- The optional reconfirmation ranking is outside this candidate’s shipped scope.

## Comparison totals

Method order is nearest first, best fit, then Raahat. These are proposed or covered places in synthetic fixtures.

| Fixture | Single batch | Two waves |
| --- | --- | --- |
| Nine people | 5 / 9 / 9 | 5 / 9 / 5 |
| Fifteen people | 12 / 12 / 15 | 12 / 12 / 12 |

Both batch totals were observed in the hosted interface. The hosted 15-person two-wave check retained five earlier commitments and proposed seven more. The independent two-wave histories are from a controlled clock. The 100-case seeded check and its 20 independent exhaustive comparisons also passed.

All 55 unit tests, 16 loopback browser scenarios, 25 deployed API checks, four paired reservation checks and 18 hosted browser scenarios passed. The initial AWS credential expiry paused fresh writes. The authenticated suites ran after access returned. The loopback results are separate from live infrastructure results. [Recorded checks](phase14-regression-results.json)

## Browser retests

The first hosted browser pass hit a readiness assertion in the offline check, a missing inline capacity summary after a genuine 409, and an offer confirmation timeout. The rerun waited for online controls before cutting connectivity, checked the refreshed shelter row and the pending G4 case after the 409, and allowed only same-key retries if an offer result was unconfirmed. A walk-in follow-up also timed out with no offer write in DynamoDB. The affected and interrupted cases passed in fresh isolated browser runs. The first attempts and the test runner hashes are retained in the results. The application under the tag remained the test target.
## Reproduce the candidate verification

Use Python 3.13, Node 20, a CLI profile for a dedicated test stack, and its configured Amplify origin. Run in a clean archive of the annotated tag. The backend and frontend tested in the local checkout come from that archive.

```sh
umask 077
trial="$(mktemp -d)"
mkdir "$trial/source"
git archive v0.1.0-rc.1 | tar -xf - -C "$trial/source"
source_revision="$(git rev-parse 'v0.1.0-rc.1^{commit}')"
cd "$trial/source"

python3.13 -B -m unittest discover -s tests -v
npm --prefix frontend ci --no-audit --no-fund
VITE_API_URL="$raahat_api" npm --prefix frontend run build
python3.13 -B -m scripts.phase10_cases --local --output "$trial/comparison.json"
python3.13 -B -m scripts.allocation_study --seed 8164 \
  --source-revision "$source_revision" --output "$trial/allocation.json"
```

Once authenticated, use the exact API revision for the target deployment and the existing disposable fixture runners.

```sh
python3.13 -B -m scripts.phase9_aws_smoke \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" --output "$trial/recovery.json"

python3.13 -B -m scripts.phase11_aws_checks \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --source-revision "$source_revision" --output "$trial/protocol.json"

python3.13 -B -m scripts.reservation_races \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --source-revision "$source_revision" --distinct 2 --identical 2 --output "$trial/races.json"

mkdir "$trial/browser-recovery" "$trial/browser-walkthrough"
python3.13 -B -m scripts.seed_phase9 --table "$raahat_table" \
  --origin "$raahat_origin" --output "$trial/browser-recovery/invites.local.json"
node scripts/phase9_browser.mjs "$chrome_executable" \
  "$trial/browser-recovery/invites.local.json" "$raahat_api" "$trial/browser-recovery"

python3.13 -B -m scripts.phase10_cases --table "$raahat_table" \
  --origin "$raahat_origin" --output "$trial/browser-walkthrough/invites.local.json" \
  --only last-four alternate lost-reply stale-batch families waves nine fairness walk-in untouched
node scripts/phase10_browser.mjs "$chrome_executable" \
  "$trial/browser-walkthrough/invites.local.json" "$raahat_api" "$trial/browser-walkthrough" \
  last-four alternate lost-reply stale-batch families waves nine fairness walk-in untouched
```

If the Python installation lacks the system certificate chain, set `SSL_CERT_FILE=/etc/ssl/cert.pem` on macOS. Keep invite files and diagnostics in the owner-only temporary directory. Run the API and browser checks sequentially to respect the live API’s throttle. Start the Phase 9 browser runner promptly after seeding, since the expiry fixture intentionally uses short holds.

For the browser retests, use the two harness files in the Phase 14 verification commit with the tagged application checkout. The results record both test file hashes. These changes only adjust test readiness, capacity verification and same-key retry timing.
