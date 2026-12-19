# Phase 15 submission package review

Reviewed on 19 December 2026 against frozen tag `v0.1.0-rc.1` and the Phase 14 evidence. The tag points to Git revision `68df3c21a9c105dc72b0fcb3f90aeffbb09fe1ea`. The live API and web identity checks remain in the [Phase 14 report](phase14-regression.md).

## Verification

| Check | Result |
| --- | --- |
| Reproduce from a clean archive of the frozen tag | All 55 Python tests passed. A clean npm installation from the lockfile, the TypeScript and Vite build, SAM template lint and SAM build passed. |
| Reproduce the comparison | Both batch and both two-wave examples reproduced their expected totals. All 100 seeded cases completed, all 20 independent exhaustive checks matched and all six monitored invariants held. |
| Source snapshot substitute | The fictional fixture loaded through the frozen version-pinned S3 reader with a stubbed S3 response. The same data supplied zero usable places on a directory-only board. |
| Repository scope | Reviewed the candidate tree, reachable Git history and tracked redacted evidence against patterns for provider credentials, role invitations, run identifiers and private paths. No matching files were found. Commit email addresses used GitHub’s noreply domain. |
| Local media | Decoded ten local videos, screened 162 screenshots and video samples at a two-second interval, and scanned the rehearsal captions and run sheet. No configured credential, invitation or contact markers were detected. The rehearsal backup checksum matched, the archive restored, and its video measured 2:40. |
| Repository access | GitHub confirmed the repository was private during review. |

The content and media scans are pattern checks with sampled OCR. The final video needs its own end-to-end visual and audio review. Phase 15 verified the local build commands and existing hosted evidence. A separate reviewer deployment was outside this phase.

## Materials for publication

- Use the [submission writeup](../docs/submission-writeup.md), [credits](../docs/credits.md) and redacted evidence in this directory.
- Use the [fictional snapshot](../fixtures/synthetic-directory-snapshot.json) for independent reproduction. The official directory and occupancy pages are cited for the dated observation. No redistribution permission for the raw material was established during the review. Raw captures, the private versioned snapshot and raw test exports stay out of the repository. [Source provenance](shelter-snapshot.md)
- Review the final edit and captions for working role links, identifiers and raw source material before uploading. Check signed-out playback of the public or unlisted YouTube link, confirm the runtime is under three minutes, and add the link to the writeup. The current backup is a rehearsal.
- Obtain the owner’s approval before changing repository visibility. The official submission requires a public repository, the writeup and a public or unlisted video. [Official submission rules](https://www.wemakedevs.org/aws/winter/rules)
