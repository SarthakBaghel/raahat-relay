# Phase 16 demo verification

**The Last Four Places** is a 2:24 walkthrough of the frozen prototype. Nisha, Kabir and Farah are the demo volunteer, coordinator and caretaker. Meera’s family is case F4 and Arun’s family is case G4 in the recorded screens. Neem and Peepal are demo names for shelters A and B. The video uses recorded browser checkpoints from Amplify job 3 and redacted records from AWS API revision `366e64b784a4`. The DUSIB card supplies dated directory context. [Frozen candidate](phase14-regression.md) · [Source provenance](shelter-snapshot.md)

| Time | Content |
| --- | --- |
| 0:00 | Nisha needs four places together for Meera’s family. Kabir checks the dated directory. |
| 0:24 | Neem offers the last four places. Kabir secures one hold and the stale approval is rejected. Arun’s family waits. |
| 0:47 | Neem withdraws. Nisha stays with the family while Kabir gets a fresh offer from Farah at Peepal. |
| 1:07 | Nisha receives departure confirmation. Farah records one arrival for all four people. |
| 1:24 | The alternate outcome shows a withdrawal after departure and four places protected in manual review. |
| 1:32 | A separate batch shows 12 versus 15 proposed places and equal coverage of 12 across two waves. |
| 1:54 | A separate AWS run connects the CloudWatch approval and stale rejection with one DynamoDB hold, one receipt and an exact retry. |
| 2:16 | Meera’s family arrived. Arun’s family still waits. |

[Hosted captures](phase10-results.json) · [AWS trace](aws-trace.md)

## Export checks

- FFprobe measured 144.000 seconds. The 1920 × 1080 H.264 video has 3,456 frames at 24 fps with AAC narration. FFmpeg decoded video and audio end to end at normal speed in 143.441 seconds with no errors. A separate isolated Chrome session rendered the first frame, sought to the end and reached playback completion.
- The 19 English caption cues fit within the runtime. Captions are burned into the video and supplied as SRT. The narrated track measured -16.46 LUFS and -1.45 dBTP.
- Checked 17 samples at 640 × 360. OCR recognized the expected text at 13 checkpoints. A visual inspection confirmed the remaining 4. OCR of all 55 distinct rendered frames and a caption scan found no configured credential, contact or invitation markers.
- Local MP4 SHA-256 is `44a1885d5d4cf09771ad82779444e7c7100354cc909a8b0581fd37b3d736782d`. The MP4, SRT and checksum manifest are in the ignored local Phase 16 artifact directory.

The final narration was generated locally with Kokoro. The project writeup credits this and the earlier private scratch narration. The unlisted YouTube upload and signed-out playback check remain pending. The repository stays private until the owner approves publication. [Credits](../docs/credits.md) · [Official rules](https://www.wemakedevs.org/aws/winter/rules)
