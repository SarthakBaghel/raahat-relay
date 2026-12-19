# Raahat Relay

**Raahat Relay helps a winter outreach team decide when a whole family can safely set out for a shelter.** It is a working AWS-hosted prototype built for WeMakeDevs × AWS Winter Hacks.

## The problem

On a cold night, a volunteer with a family of four needs a current confirmation for four places together. A public shelter directory can give useful context. For example, the reviewed Delhi record lists 50 places, revises the capacity to 20, and reports 26 occupants on the night of 16 December 2026. These are dated records. Raahat Relay marks current availability as unknown until a caretaker confirms an offer in the trial. [DUSIB source and captured evidence](../evidence/shelter-snapshot.md)

## What I built

A volunteer reports a group at a staged landmark. The coordinator compares feasible allocations and approves one plan. A caretaker confirms their shelter’s current total and separately accepts or declines each referral. The volunteer sees instructions to wait until the app confirms departure. The assigned caretaker records arrival.

The demo follows Nisha, a volunteer helping Meera’s family of four (case F4). Two coordinators see the same four places at Neem Shelter (A). Kabir secures one hold and the stale request receives HTTP 409. Neem accepts the referral and then withdraws before departure, so Nisha keeps the family waiting. Farah confirms four fresh places at Peepal Shelter (B). Kabir approves the new plan, Farah accepts and records one arrival for all four people. If Neem withdraws after departure, the family enters manual review and all four places stay committed at A. The video uses fictional names with verified browser captures. [Hosted walkthrough results](../evidence/phase10-results.json)

## Where AWS fits

| Service | What it does |
| --- | --- |
| Amplify Hosting | Serves the React coordinator, volunteer and caretaker views. |
| API Gateway and Lambda | Expose HTTPS routes. The Python handler checks expiring role grants and server-side deadlines, computes the plan and validates each transition. |
| DynamoDB | Stores the versioned board, scoped grants, events and durable command receipts. Conditional transactions keep reservations atomic. A retry with the same key and body can recover the original receipt. |
| Private S3 | Holds a pinned version of the dated directory snapshot. The application keeps this context separate from staged offers. |
| CloudWatch | Links a redacted approval, its stale conflict and the original receipt recovered on retry. |

[Engineering decisions](../evidence/engineering-decisions.md) · [AWS trace](../evidence/aws-trace.md)

## What I verified

- In a separate 15-person batch, Raahat proposed places for all 15 people. Nearest first and largest first with best fit proposed 12 each. In the two-wave replay, all three covered 12 because earlier commitments stayed fixed. In the separate nine-person two-wave example, best fit covered nine and Raahat covered five. These are proposal and simulated coverage counts. [Comparison cases](../evidence/phase10-results.json)
- The seeded study completed 60 static and 40 timed cases. All 20 exhaustive cross-checks agreed with the solver. The timed cases showed that equal coverage can choose different groups and involve different distances. [Allocation evidence](../evidence/phase11-results.md)
- Fifty distinct-key approval pairs and five matching-key pairs passed in staged AWS runs. Each pair left one hold and one durable receipt. The frozen build also passed 25 fresh AWS API checks and 18 hosted browser scenarios after isolated test retries. [Concurrency evidence](../evidence/concurrency-results.json) · [Frozen candidate regression](../evidence/phase14-regression.md)

## Limits and credits

The offers, people and closures were staged. Testing used synthetic trials and terminal-driven Chrome, including mobile-sized views. Physical phones, field operation, participant outcomes and coordination speedup remain unverified. A pilot would need shelter operators to agree on authority to hold places, category checks, offline walk-ins and escalation when a family is already travelling. [Evidence limits](../evidence/limitations.md)

I built this as a solo entry. OpenAI Codex assisted with planning, implementation, testing and documentation. DUSIB supplied the public source material used for dated context. [AI, sources, tooling and dependency credits](credits.md)

## Demo

**The Last Four Places** runs 2:24 and includes English captions. The local export passed Phase 16 review. The YouTube link is pending upload and signed-out playback verification. [Demo checks](../evidence/phase16-demo.md)
