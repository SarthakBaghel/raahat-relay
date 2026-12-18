# Phase 10 winter-night rehearsal

The hosted scenarios use separate, expiring trial invitations and synthetic groups. The rehearsals use the ordinary app controls on the deployed site. Direct API reads verify versions, proposals and event history. The stale referral and historical receipt probes use the same authorized demo invitations. The production frontend and API revisions were reused.

## Hosted walkthroughs

| Scenario | What the rehearsal verifies |
| --- | --- |
| The Last Four Places | Two coordinators see the same F4 proposal, fingerprint and version. The second approval is delayed after it leaves the app and gets an actual AWS 409 after the first commits. The refreshed board shows four committed, zero usable and one approval. G4 and P2 keep their state. |
| A Shelter Closes | After A accepts F4, A withdraws before departure. The board gives the reasons no eligible shelter remains. A fresh four-place offer at B requires a new preview, approval and acceptance before departure. F4 arrives at B. The old referral fails with 409. G4 keeps waiting and P2 remains at C. |
| Alternate closure | F4 departs for A before the withdrawal. Four places stay committed at A during manual review. A new offer at B cannot move F4. |
| Lost approval reply | A separate browser trial drops the response after AWS returns success. Retrying the exact request recovers the same receipt with one approval event and one hold. |
| Stale batch | A preview proposes groups at A and B. A withdraws before the pending approval reaches AWS. The stale approval creates zero holds. The new preview at B is separate. |
| Families First | Batch proposal counts are 15 for Raahat and 12 each for nearest first and best fit. The displayed segments match the API. In the two-wave hosted trial, five reserved places at A plus seven new proposals cover 12 of the 15 people. |
| Fairness and walk-in | The 20-minute F4 fairness warning has a backup frame. The independent walk-in trial reduces A from four to three while F4 is travelling. Four places stay committed and the site has a shortfall of one. |
| Isolation | An untouched trial stays at version zero with no events. The same ordered closure is repeated on a fresh trial. |

The nine-person counterexample uses a controlled clock and separate histories for each policy. The hosted static batch ties Raahat with best fit at nine. In the staged two-wave comparison, best fit reserves the first pair at B and covers nine. Raahat and nearest first reserve the first pair at A and cover five. The group arriving later is absent from the first decision. These figures combine fixed places and feasible proposals.

## Reproduce from the terminal

Use the approved origin for a deployed test stack, its API URL and table, and working AWS CLI access. Keep the invitation file in a private temporary directory.

```sh
umask 077
phase10_dir="$(mktemp -d)"

python3.13 -B -m scripts.phase10_cases --local \
  --output "$phase10_dir/comparison-results.json"

python3.13 -B -m scripts.phase10_cases --table "$raahat_table" \
  --origin "$raahat_origin" --output "$phase10_dir/invites.local.json"

node scripts/phase10_browser.mjs "$chrome_executable" \
  "$phase10_dir/invites.local.json" "$raahat_api" "$phase10_dir"

python3.13 -B -m scripts.record_phase10 \
  --results "$phase10_dir/browser-results.json" \
  --destination artifacts/phase10 --metadata "$phase10_dir/clips.json"
```

Staged invitations expire after four hours. Post each offer through the caretaker's ordinary form just before rehearsing it. The preexisting historical offers and pinned arrivals come from the fixtures. The video encoder requires Pillow, FFmpeg and the macOS fonts used by the rehearsal. It encodes actual browser checkpoints with captions. These clips are separate from the synchronized HTTP evidence. [Phase 8 synchronized HTTP checks](concurrency-results.json)
