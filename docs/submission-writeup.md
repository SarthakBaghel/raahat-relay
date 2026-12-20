# Raahat Relay

[Watch the 2:45 demo on YouTube](https://youtu.be/6U37p90XFVc) · Team Galactico · AWS Winter Hacks 2026

**Two families need shelter in Delhi. Two coordinators see the same four places. Can either volunteer tell a family to leave?**

Raahat Relay answers that question in two steps. A reservation temporarily holds the places. Even after a caretaker accepts, the volunteer waits until the server confirms departure. That distinction matters if a shelter closes while a family is getting ready to leave.

## The problem

On a cold night, a volunteer with a family of four needs a current confirmation for four places together. A public shelter directory can give useful context. For example, the reviewed Delhi record lists 50 places, revises the capacity to 20, and reports 26 occupants on the night of 16 December 2026. These are dated records. Raahat Relay marks current availability as unknown until a caretaker confirms an offer in the trial. [DUSIB source and captured evidence](../evidence/shelter-snapshot.md)

## How the handoff works

In the 2:45 demo, a caretaker enters four available places at Shelter A. The coordinator’s board shows eight people requesting shelter, four proposed places for Meera’s family and four people still waiting. Two coordinators approve the same plan. The demo deliberately delays one request. It receives HTTP 409 because the first approval has already changed the board.

Shelter A accepts Meera’s family, then withdraws before departure. Nisha, their volunteer, sees “Wait for confirmation.” The family keeps its place in the queue. When Shelter B offers four places, the coordinator approves a fresh reservation and the new caretaker accepts. Nisha requests departure. Only after the server confirms does the app show directions. The caretaker records one arrival for all four people.

If the shelter withdraws while the family is travelling, Raahat keeps the four places committed and flags the case for human review. [Hosted walkthrough results](../evidence/phase10-results.json)

## Where AWS fits

| Service | What it does |
| --- | --- |
| Amplify Hosting | Serves the React coordinator, volunteer and caretaker views. |
| API Gateway and Lambda | Expose HTTPS routes. The Python handler checks expiring role grants and server-side deadlines, computes the plan and validates each transition. |
| DynamoDB | Stores the versioned board, scoped grants, events and durable command receipts. Conditional transactions keep reservations atomic. A retry with the same key and body can recover the original receipt. |
| Private S3 | Holds a pinned version of the dated directory snapshot. The application keeps this context separate from staged offers. |
| CloudWatch | Links a redacted approval, its stale conflict and the original receipt recovered on retry. |

[Engineering decisions](../evidence/engineering-decisions.md) · [AWS trace](../evidence/aws-trace.md)

## Test results

- In a separate 15-person batch, Raahat proposed places for all 15 people. Nearest first and largest first with best fit proposed 12 each. In the two-wave replay, all three covered 12 because earlier commitments stayed fixed. In the separate nine-person two-wave example, best fit covered nine and Raahat covered five. These are proposal and simulated coverage counts. [Comparison cases](../evidence/phase10-results.json)
- The seeded study completed 60 static and 40 timed cases. All 20 exhaustive cross-checks agreed with the solver. The timed cases showed that equal coverage can choose different groups and involve different distances. [Allocation evidence](../evidence/phase11-results.md)
- Fifty distinct-key approval pairs and five matching-key pairs passed in staged AWS runs. Each pair left one hold and one durable receipt. The frozen build also passed 25 fresh AWS API checks and 18 hosted browser scenarios after isolated test retries. [Concurrency evidence](../evidence/concurrency-results.json) · [Frozen candidate regression](../evidence/phase14-regression.md)

## Limits and credits

The offers, people and closures were staged. Testing used synthetic trials and terminal-driven Chrome, including mobile-sized views. Physical phones, field operation, participant outcomes and coordination speedup remain unverified. A pilot would need shelter operators to agree on authority to hold places, category checks, offline walk-ins and escalation when a family is already travelling. [Evidence limits](../evidence/limitations.md)

OpenAI Codex assisted with planning, implementation, testing, documentation and video editing. Kokoro generated the narration for the AI-voiced cut. DUSIB supplied the public source material used for dated context. [AI, sources, tooling and dependency credits](credits.md)

## What to watch in the demo

**The Last Four Places** runs 2:45 with English captions. The deployed app runs on AWS Amplify with an API in Mumbai. The walkthrough uses two synchronized browser views, earlier verified screenshots and fictional cases. [Deployment checks](../evidence/deployment-7c9cc4f8e489.json)

| Time | What the demo shows |
| --- | --- |
| 0:23 | The caretaker saves an offer on the left. The coordinator’s board updates on the right. |
| 0:41 | Two browsers approve the same plan. One hold succeeds and the other request conflicts. |
| 1:00 | Shelter A withdraws. Meera’s family keeps its place in the queue. |
| 1:18 | Nisha requests departure for Shelter B. Directions appear after confirmation. |
| 1:31 | An alternate outcome shows how a closure during travel triggers human review. |
| 1:47 | A separate matching example shows how one more family fits and why timing changes the result. |
| 2:10 | A DynamoDB transaction and a redacted CloudWatch trace explain the results of 50 independent staged approval pairs. |
| 2:34 | Meera’s family has arrived. Arun’s family is still waiting. |
