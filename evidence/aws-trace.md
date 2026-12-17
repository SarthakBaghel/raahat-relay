# Phase 2 AWS approval trace

On 17 December 2026, deployment `06dc39e59c1d` in Mumbai approved the seeded F4 preview. The request aliases below match the redacted export. [Recorded run](concurrency-results.json)

| Request | HTTP result | CloudWatch and DynamoDB evidence |
| --- | --- | --- |
| `request-12` | 200 approval | CloudWatch recorded version 1 and one hold. The DynamoDB approval event identifies the same request and resulting version. |
| `request-13` | 409 stale version | The subsequent strongly consistent read found the same state and approval event. |
| `request-14` | 200 replay | CloudWatch recorded a replay of `request-12`. The original receipt and one hold remained at version 1. |
| `request-15` | 409 reused key with a changed body | The final read found the same state and event as after approval. |

Before approval, A offered four places, had zero committed and had four usable. After approval, A had four committed and zero usable. The offer and hold lasted 15 and five minutes respectively. Two independent grants received the same preview. The commands were submitted in order. The synchronized workload is scheduled for a later phase.
