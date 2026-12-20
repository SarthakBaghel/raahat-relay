# Phase 16 demo verification

## Current walkthrough (2:45)

[Watch the demo on YouTube](https://youtu.be/6U37p90XFVc). The deployed walkthrough starts at 0:23, competing approvals at 0:41 and AWS evidence at 2:10. See the [current chapter list](../docs/submission-writeup.md#what-to-watch-in-the-demo).

FFmpeg decoded the full 164.7-second personal voiceover export without errors. The 1080p video runs at 24 fps and includes 74 English caption cues.

## Earlier cut (2:25)

The earlier 2:25 cut added two Chrome recordings on Amplify job 4 and API revision `7c9cc4f8e489`. At 0:27 two browser sessions act on the same plan with one request deliberately delayed. The second response was HTTP 409. At 1:03 a mobile-sized Chrome viewport shows the departure request, wait state and directions to B. The trial reached confirmed arrival. The screen recordings are cropped and slowed for readability. Earlier screenshots and the independent 50-pair test are separate evidence.

FFmpeg decoded all 3,472 video frames and the AAC track without errors. The export runs 144.7 seconds and includes 57 English caption cues. The local MP4 SHA-256 is `9b5168cfcb70c76640399a2e831b62a84e01c1078af263712988d3aa1aa50308`.

## Original cut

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

## Original export checks

- FFprobe measured 144.000 seconds. The 1920 × 1080 H.264 video has 3,456 frames at 24 fps with AAC narration. FFmpeg decoded video and audio end to end at normal speed in 143.441 seconds with no errors. A separate isolated Chrome session rendered the first frame, sought to the end and reached playback completion.
- The 19 English caption cues fit within the runtime. Captions are burned into the video and supplied as SRT. The narrated track measured -16.46 LUFS and -1.45 dBTP.
- Checked 17 samples at 640 × 360. OCR recognized the expected text at 13 checkpoints. A visual inspection confirmed the remaining 4. OCR of all 55 distinct rendered frames and a caption scan found no configured credential, contact or invitation markers.
- Local MP4 SHA-256 is `44a1885d5d4cf09771ad82779444e7c7100354cc909a8b0581fd37b3d736782d`. The MP4, SRT and checksum manifest are in the ignored local Phase 16 artifact directory.

Kokoro generated the narration for the original cut and the AI-voiced guide. [Credits](../docs/credits.md) · [Official rules](https://www.wemakedevs.org/aws/winter/rules)
