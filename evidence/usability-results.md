# Phase 12 coordination rehearsal

**No participant comparison.** There were zero participants, zero teams, and zero participant task attempts. The plan’s fallback used separate scripted workflows with fictional cases. The manual workflow used a local dated-directory CSV and a shared-file CSV stand-in. The Relay workflow used the hosted app on independent coordinator, volunteer, and two caretaker Chrome sessions. This evidence records whether each workflow reached the intended states.

## Participant scorecard

| Measure | Directory + shared sheet | Raahat Relay |
| --- | --- | --- |
| Participants, teams and attempted tasks | 0 / 0 / 0 | 0 / 0 / 0 |
| Participant tool order | Unmeasured | Unmeasured |
| Time to first suitable acceptance | Unmeasured | Unmeasured |
| Withdrawal to replacement acceptance and cue-to-publication time | Unmeasured | Unmeasured |
| Duplicate attempts or assignments, category errors and premature departures | Unmeasured | Unmeasured |
| Missed updates, help requests and unaided decisions to wait | Unmeasured | Unmeasured |
| Completed arrivals and unaided safe handoffs | Unmeasured | Unmeasured |

## Scripted workflow

The two runs used F4, a fictional family of four, A's current four-place offer, B's expired offer and P2's existing arrival at C. The facilitator withdrew A immediately after first acceptance and before departure. A separate prompt allowed the caretaker at B to publish four places at least 30 seconds after the withdrawal. The local shared-file run came first. Both scripts used the same eight-minute upper limit and the same required role order.

The local shared file used explicit operator steps and fresh reads of the shared state. The Relay script used the ordinary app controls and independently inspected the AWS event history. It held one successful departure response briefly in the browser to check the pending instruction before releasing it.

Participant difficulty, comprehension, practice effects, relative time and intervention rates were unmeasured. The scripted checks can show workflow state changes and their visibility. Any execution issue and retest is listed in the results as a verification detail.

### Verified workflow results

Both scripted workflows respected the backup cue, waited through the gap, required new approval and acceptance at B, and ended with one arrival of four people. The original request time and the unrelated P2 arrival were preserved. On Relay, directions stayed hidden while the browser held the successful departure response. All four roles agreed at version 8 after reload.

The initial hosted run reached one durable arrival, but a browser reload timed out. A separate AWS read confirmed version 8 for each role and the eight expected events. I updated the runner to wait for each role to reach version 8 and pace its reloads. A fresh scripted trial passed. The failed reload screen was unavailable after the browser exited. This was a verification issue observed during a scripted run. There was no participant usability finding or participant retest.

## Reproduce

Use Node, Chrome, Python 3.13, the deployed API URL and approved frontend origin, and an AWS CLI profile with permission to seed disposable rows in your test table. Run from the repository root. The owner-only temporary directory holds the local sheet and role invitations.

```sh
umask 077
phase12_dir="$(mktemp -d)"

python3.13 -B -m scripts.phase12_trials manual \
  --output "$phase12_dir/manual.json"

python3.13 -B -m scripts.phase12_trials seed \
  --table "$raahat_table" --origin "$raahat_origin" \
  --output "$phase12_dir/invites.local.json"

node scripts/phase12_browser.mjs "$chrome_executable" \
  "$phase12_dir/invites.local.json" "$raahat_api" "$phase12_dir"
```

The scripts generate separate `manual.json` and `relay.json` results. The local script writes a dated directory and a shared-file CSV for the facilitator's trial. The seeded AWS links expire after four hours. The five-minute test hold and the 30-second cue run on real clocks.

[Scripted results](phase12-scripted-results.json) · [Evidence limits](limitations.md)
