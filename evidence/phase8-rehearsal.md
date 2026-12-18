# Phase 8 handoff rehearsal

The rehearsal uses staged groups and an existing AWS demo deployment. The browser test uses independent Chrome processes driven from the terminal. The volunteer and caretaker use 360 px viewports. Physical phones and mobile data require the separate check below.

## Reproduce the hosted checks

Use a test deployment with an allowed web origin and working AWS CLI access. Fetch the API URL, table name, log group and deployed revision from the stack. Run from the repository root. These commands seed disposable AWS trial records. Keep invitations and the raw request correlation file outside the repository.

```sh
umask 077
run_dir="$(mktemp -d)"
export SSL_CERT_FILE=/etc/ssl/cert.pem
source_revision="$(git rev-parse HEAD)"

python3.13 -B -m scripts.reservation_races \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --source-revision "$source_revision" --distinct 2 --identical 2 \
  --output "$run_dir/races.json"

python3.13 -B -m scripts.seed_phase8 --table "$raahat_table" \
  --origin "$raahat_origin" --output "$run_dir/invites.local.json"

node scripts/phase8_rehearsal.mjs "$chrome_executable" \
  "$run_dir/invites.local.json" "$raahat_api" "$run_dir"

python3.13 -B -m scripts.phase8_trace --table "$raahat_table" \
  --log-group "$raahat_log_group" --trace "$run_dir/handoff-trace.local.json" \
  --output "$run_dir/arrival-trace.json"
```

On macOS the Chrome executable is usually `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`. AWS scripts default to profile `raahat-relay` and region `ap-south-1`. Override them with `--profile` and `--region` if needed. The certificate override applies to the macOS Python setup used for these checks.

One approval with a distinct key wins and the other receives a stale-version 409. A matching-key pair produces one original response and one replay. In both tests a strongly consistent read should find a single hold and event, version zero to one, four committed and zero available. Retrying the same command under the same scope returns the original receipt. Changing the body under that key produces 409 and leaves the ledger unchanged.

The hosted handoff runs on a fresh board and two independent resets. It uses ordinary app controls for the offer, request, approval, acceptance, departure and arrival. The browser drops one successful departure response after AWS has returned it, then retries the identical command. Directions remain hidden until the receipt is recovered. The separate refusal rehearsal delays one coordinator's board refresh so the deployed API receives a stale approval. The browser then shows the actual 409 and refreshed capacity. After the caretaker withdraws, the volunteer waits, the expired backup stays excluded and the prior arrival remains committed.

## Reproduce the seeded allocation preflight

```sh
python3.13 -B -m scripts.allocation_study --seed 8164 \
  --source-revision "$(git rev-parse HEAD)" --output "$run_dir/allocation-study.json"
```

The default run has 60 static boards and 40 controlled-clock timelines. Timed policies keep separate earlier commitments and see the same external events as they happen. The runner writes inputs, intermediate decisions, waits, outcomes and failing seeds. Twenty small static cases use an independent Cartesian enumeration of the ordered objective and repeat it with reversed input order. These are synthetic checks. The paced AWS sample and analysis planned for Phase 11 are separate.

## Physical phone checklist

Ask the project maintainer for a fresh `--physical` trial. Use the volunteer invitation on phone A, the Shelter A caretaker invitation on phone B and the coordinator invitation on a laptop. Keep the same trial across all three devices and keep the invitations private. The links expire four hours after seeding. Use fictional names and the staged landmark.

```sh
umask 077
phones_dir="$(mktemp -d)"
python3.13 -B -m scripts.seed_phase8 --physical --table "$raahat_table" \
  --origin "$raahat_origin" --output "$phones_dir/invites.local.json"
role=volunteer-a
jq -er --arg role "$role" '.trials.phones[$role]' "$phones_dir/invites.local.json" | pbcopy
```

Repeat the clipboard command with `role=caretaker-a` and `role=coordinator-a` for their respective devices. Keep the invitation file and clipboard contents private.

1. On both phones turn Wi-Fi off, check the right role and test tap targets, form focus, Hindi labels and horizontal scrolling. If possible use Safari on one phone and Chrome on the other.
2. On phone B post four places. On phone A wait until the new board version is visible and submit one four-person family request. On the laptop approve it. Phone A must show **Wait for confirmation** and no directions. Phone B must show one reserved group.
3. Accept on phone B. Phone A should show **Request departure** within two successful five-second polls with the page kept active. Tap once and check that directions only appear after **Departure confirmed**. Phone B then confirms arrival. The laptop should show one arrival, four committed and zero usable. Record approximate wait for each role. Use a manual refresh only after measuring the automatic update.
4. Refresh each page and check that it keeps the role and latest state. During the departure stage, briefly toggle airplane mode and verify the volunteer screen hides directions while offline. Reconnect and wait for a successful refresh before any further action. A fast repeated tap should never create another ledger event. The reproducible lost-response case is covered by the terminal harness.
5. Record device model, OS, browser, network, visible result, approximate elapsed seconds and any failure. Keep raw invitation links and screenshots of credentials out of the notes.
