# Phase 9 expiry and withdrawal recovery

The coordinator automatically reconciles expired holds after a successful board read while the tab is visible. The existing AWS endpoint checks the version and deadlines and stores the releases with one event. The board stays blocked for approval while expiry cleanup is pending. Other roles can read the projected safe state before the coordinator writes the release.

The coordinator's **What changed?** panel uses the deployed event history for the affected case, former shelter and actual reason. It shows the original request time, the next actor and other commitments still on the board. A reopened group needs a new plan, reservation and caretaker acceptance. A travelling group enters manual review with its original places committed.

A caretaker whose change receives a conflict sees an unresolved notice that survives reload. Reviewing the latest offer opens the previous draft for explicit confirmation. A replacement offer is identified before the draft can be submitted again. A lost response uses the stored request and idempotency key instead. The historical receipt is followed by a fresh board read.

## Reproduce against AWS

Use working AWS CLI credentials for a test stack with the deployed Phase 9 frontend. Read the API URL, table, log group and build revision from the stack. On this macOS Python installation the certificate override enables verification of the API Gateway certificate. Disposable trial data is staged. Keep invitation files out of the repository.

```sh
umask 077
phase9_dir="$(mktemp -d)"
export SSL_CERT_FILE=/etc/ssl/cert.pem

python3.13 -B -m scripts.phase9_aws_smoke \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --output "$phase9_dir/aws-results.json"

python3.13 -B -m scripts.seed_phase9 --table "$raahat_table" \
  --origin "$raahat_origin" --output "$phase9_dir/invites.local.json"

node scripts/phase9_browser.mjs "$chrome_executable" \
  "$phase9_dir/invites.local.json" "$raahat_api" "$phase9_dir"

python3.13 -B -m unittest discover -s tests -v
npm --prefix frontend run build
```

Run the browser checks immediately after seeding because the expiry fixture intentionally has a short hold. Keep the API suite and browser checks sequential to limit shared API throttling. Simulated network delays occur in Chrome and the tested 409 responses come from AWS. Client-side clocks were used only for local exact-boundary checks. The live deadline cases compare responses and event timestamps against deadlines using AWS server time.

See the [recorded results](recovery-results.json) for separate AWS API, hosted browser and local verification. The test fixtures represent a staged winter shelter scenario.
