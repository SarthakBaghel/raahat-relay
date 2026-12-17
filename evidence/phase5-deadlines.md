# Phase 5 requests and deadlines

A request uses a landmark ID already listed on the run. A caretaker can publish and replace the offer for their own site. An offer lasts 15 minutes. An unstarted hold lasts up to five minutes and can end sooner at the offer deadline. The deadline comparison is strict, so an action at the deadline is too late.

GET detects overdue holds and projects them as open without writing the board. A new command reconciles due releases first and asks the caller to refresh. An exact retry can recover its historical receipt before reconciliation. Replacing an offer preserves existing valid hold deadlines. Phase 6 adds the referral actions, and Phase 9 triggers cleanup from the coordinator interface. Phase 5 rejects offers that would undercut existing commitments until the planned reduction transitions are available.

## Reproduce

Run the unit suite for second-before, exact-deadline and second-after checks under an isolated clock. This includes hold and offer guards for both HELD and ACCEPTED states and a controlled transaction conflict during cleanup.

```sh
python3.13 -B -m unittest discover -s tests -v
```

Read the API and table name from the SAM outputs and use an allowed frontend origin. The smoke script creates disposable synthetic trials. It measures the normal offer and hold duration on new API writes, then evaluates seeded near-term deadlines against live AWS server time. This keeps the expiry check repeatable without waiting 15 minutes. On macOS, use `SSL_CERT_FILE=/etc/ssl/cert.pem` if the Python trust store needs it.

```sh
raahat_test_dir="$(mktemp -d)"
python3.13 -B -m scripts.phase5_aws_smoke \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --profile "$raahat_profile" --region "$raahat_region" \
  --revision "$raahat_revision" --output "$raahat_test_dir/phase5.json"
```

## Recorded verification

All 41 local tests passed. The deployed smoke verified the PUT preflight, site scoping, intake and offer retries, and the real 15-minute and five-minute durations. The old preview returned HTTP 409 with the board still at version 0. A live read treated the expired hold as OPEN while the offer was fresh. Reconciliation released it once, preserved the original wait and pinned arrival, and returned the same release on retry. A subsequent offer did not revive the closed hold. All five Phase 4 AWS cases passed again, including the traced stale approval and retry. [Recorded results](phase5-deadline-results.json)
