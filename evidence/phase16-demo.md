# Phase 16 demo verification

**The Last Four Places** is a 2:45 demo of the frozen prototype `v0.1.0-rc.1`. The video uses recorded browser checkpoints from Amplify job 3 and redacted records from AWS API revision `366e64b784a4`. The people and offers are staged. The dated DUSIB card and the audited AWS responses are attributed separately. [Frozen candidate](phase14-regression.md) · [Source provenance](shelter-snapshot.md)

| Time | Content |
| --- | --- |
| 0:00 | The volunteer sees F4 waiting and the coordinator checks the dated directory. |
| 0:25 | A separate trial shows 12 versus 15 proposed places and equal coverage of 12 across two waves. |
| 0:47 | A coordinator wins the last-four race. The other receives a stale response. |
| 1:09 | Shelter A withdraws. The family waits through the unavailable and expired offers, then gets a fresh reservation at B. |
| 1:29 | A scripted delayed reply keeps directions hidden. The hosted walkthrough shows confirmed departure and one arrival. The alternate trial shows four places protected in manual review after departure. |
| 1:59 | The allocation study and a separate scripted reload failure and retest. |
| 2:16 | The redacted CloudWatch and DynamoDB trace connects one approval, one hold and an exact retry. The distinct-key count comes from a separate paired API run. |
| 2:38 | F4 arrived. G4 still waits. The final card discloses what a real pilot still needs. |

[Hosted captures](phase10-results.json) · [Scripted retest](phase12-scripted-results.json) · [AWS trace](aws-trace.md)

## Export checks

- FFprobe measured 165.000 seconds. The 1920 × 1080 H.264 video has 3,960 frames at 24 fps with AAC narration. FFmpeg decoded video and audio end to end at normal speed in 164.5 seconds with no errors. A separate isolated Chrome session rendered the first frame, sought to the end and reached playback completion.
- The 23 English caption cues fit within the runtime. Captions are burned into the video and supplied as SRT. The narrated track measured -16.54 LUFS and -1.47 dBTP.
- Checked 17 samples at 640 × 360. OCR recognized the expected text at 14 checkpoints. A visual inspection confirmed the remaining 3. OCR of all 66 distinct rendered frames and a caption scan found no configured credential, contact or invitation markers.
- Local MP4 SHA-256 is `c07b2d4147cf6dfa8c1550b3f80cb1ea183474f3ab7ae5141cc4da60bb873240`. The MP4, SRT and checksum manifest are in the ignored local Phase 16 artifact directory.

The final narration was generated locally with Kokoro. The project writeup credits this and the earlier private scratch narration. The unlisted YouTube upload and signed-out playback check remain pending. The repository stays private until the owner approves publication. [Credits](../docs/credits.md) · [Official rules](https://www.wemakedevs.org/aws/winter/rules)
