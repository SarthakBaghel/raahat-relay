# Phase 2 AWS approval trace

On 17 December 2026, deployment `06dc39e59c1d` in Mumbai approved the seeded F4 preview. The request aliases below match the redacted export. [Recorded run](concurrency-results.json)

| Request | HTTP result | CloudWatch and DynamoDB evidence |
| --- | --- | --- |
| `request-12` | 200 approval | CloudWatch recorded version 1 and one hold. The DynamoDB approval event identifies the same request and resulting version. |
| `request-13` | 409 stale version | The subsequent strongly consistent read found the same state and approval event. |
| `request-14` | 200 replay | CloudWatch recorded a replay of `request-12`. The original receipt and one hold remained at version 1. |
| `request-15` | 409 reused key with a changed body | The final read found the same state and event as after approval. |

Before approval, A offered four places, had zero committed and had four usable. After approval, A had four committed and zero usable. The offer and hold lasted 15 and five minutes respectively. Two independent grants received the same preview. The commands were submitted in order. The synchronized workload is scheduled for a later phase.

## Phase 8 synchronized AWS approvals

On 18 December 2026, deployment `366e64b784a4` used the existing Mumbai API. Two distinct-key pairs each returned one 200 and one stale 409. In two matching-key pairs both calls returned 200, with one original receipt and one replay in each pair. A strongly consistent DynamoDB query verified one approval event and hold per pair. The first pair in each category also links the original approval and replay in CloudWatch to its DynamoDB receipt. Request aliases in the export are scoped to these tests. [Synchronized results](concurrency-results.json)

The browser’s HTTP 200 arrival response, coordinator event history, CloudWatch action log and independent strongly consistent DynamoDB read all matched the same request. The board reached version 6 and DynamoDB stored one arrival receipt. The alias `request-01` in the rehearsal is separate from the race-test aliases. [Hosted rehearsal](phase8-results.json)

## Phase 11 paced approvals

API revision `366e64b784a4` in Mumbai. In sample `distinct-01`, CloudWatch recorded the winning approval
`request-02` as HTTP 200 and `request-01` as stale HTTP 409.
The later replay, `request-03`, returned the receipt for `request-02`.
A strongly consistent DynamoDB query found one approval receipt and one hold at version 1, including after a changed-body retry.

In matching-key sample `identical-01`, the original approval alias for the two parallel responses is
`request-103`. The request remained the only durable approval receipt. The additional
exact verification retry is `request-104`. Request aliases here are scoped to the Phase 11 run.
[Paced concurrency results](concurrency-results.json)
