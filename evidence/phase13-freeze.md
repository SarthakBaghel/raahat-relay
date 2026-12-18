# Phase 13 release freeze

Phase 12 met its exit criteria using the scripted fallback. The local shared-file workflow and the hosted Relay retest completed. There was no participant comparison. The Phase 13 candidate uses the application verified in Phase 11. [Phase 12 evidence](usability-results.md)

## Release checks

| Check | Verification |
| --- | --- |
| Backend | The source and SAM template digest matched the healthy AWS API revision `366e64b784a4` in Mumbai. |
| Frontend | A local production build with the deployed API URL matched both JavaScript and CSS assets byte for byte on Amplify job 3. |
| Trial scope | The Git comparison between Phase 11 and the freeze found no application, frontend or SAM template changes. The Phase 12 changes are test runners and evidence. |
| Local regression | All 55 local tests passed. |
| Live captures | The waiting volunteer screen shows case F4. Directory record 113 shows 50 listed, 20 revised and 26 reported on the night of 16 December 2026, with current availability unknown. |
| Release tag | The private release candidate uses annotated tag `v0.1.0-rc.1`. |

## Complete rehearsal

The nine sections follow F4’s acceptance at A, withdrawal before departure, wait, fresh referral to B and caretaker-confirmed arrival. The 15-person comparison, scripted retest and AWS receipt trace are labelled as separate evidence. The rehearsal uses actual terminal-driven browser captures, a redacted trace card, local scratch narration and captions. The narration discloses the staged conditions.

The capture runner needed two adjustments. It compares the displayed night observation case-insensitively and explicitly selects F4 because the volunteer opens on the newer G4 request. The repeated capture checked the source values and F4’s waiting instruction. A first-time viewer was unavailable, so there is no independent comprehension result.

The MP4 runs **2:40.000**. The complete one-speed terminal playback decoded without errors and took 159.497 seconds on a monotonic stopwatch. The video has H.264, AAC scratch narration and English captions. An automated 640 × 360 check located the expected labels in five sections, including F4, withdrawal, arrival and the AWS trace.

The local backup archive contains the rehearsal cut, caption file, timestamped run sheet and checksums. It passed archive validation, was extracted into a clean directory and decoded end to end. Its SHA-256 and the per-section timing are preserved in the [freeze results](phase13-freeze-results.json).

## Failure evidence retained for the demo

The Phase 12 scripted handoff reached one durable arrival, then timed out while a browser was reloading. An independent read found the final version across the authorized roles. The initial runner started reload verification before checking that each role had reached that version. The revised runner waits for every role to see it and paces the reloads. A fresh trial passed. This was a scripted verification issue. [Phase 12 initial attempt and retest](phase12-scripted-results.json)

The separate Phase 8 same-key retry regression covers a real backend defect. An identical request could miss the receipt on its first read and then see the version written by the winning request. A second strongly consistent receipt read before returning a stale error closed that gap. The local interleaving regression and the five Phase 11 matching-key pairs verified the fix. [Phase 11 paired results](concurrency-results.json)
