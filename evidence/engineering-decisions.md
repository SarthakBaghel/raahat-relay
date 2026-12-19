# Engineering decisions

The frozen application is tagged `v0.1.0-rc.1`. Its public API reported revision `366e64b784a4`, and the local build matched the frontend assets from Amplify job 3 byte for byte. [Frozen-build verification](phase14-regression.md)

## Exact search at the scale of one trial

A run admits up to six groups and six shelters. The solver considers one eligible shelter or waiting for each open group and keeps a group together. It filters out expired and withdrawn offers, category conflicts, declined offers, sites under review and insufficient usable places. The ordered objective maximizes people, then whole groups, then prefers fewer unknown distances and lower known distance. Original request order and shelter IDs resolve the remaining ties. Known distances are approximate straight-line distances. [Planner implementation](../backend/planner.py)

An unpruned search can consider up to `(shelters + 1)^groups` choices. At the current cap that is up to 117,649 complete choices before pruning. The solver skips branches whose remaining groups cannot reach the best headcount seen. It checks eligibility and capacity along the way. A larger rollout would need measured runtime, contention and fairness under a new workload.

The 15-person batch demonstrates the trade-off clearly. Raahat proposes places for 15 while each baseline proposes 12. If the first five places are already committed, all three cover 12 across two waves. In the nine-person two-wave counterexample, best fit covers nine and Raahat covers five. Earlier commitments and information available at each decision differ from a single batch. Keep processing available requests as they arrive. A coverage score gives no reason to make a family wait for future arrivals. [Replay cases](phase10-results.json)

## One versioned board and a durable receipt

One DynamoDB state item per run makes the whole proposed batch easy to validate against the same view of capacity. Approval checks the version, current grant and receipt key in a conditional transaction while updating the board and appending the event. Concurrent writes contend on one version. A stale write receives 409 and the client refreshes. This deliberately puts a shared run’s writes on one hot item. Run-scoped isolation is useful for this prototype, and a high-traffic rollout would need a new contention design. [Transaction](../backend/store.py) · [Phase 11 live checks](concurrency-results.json)

An early same-key race could miss the first receipt read, then see the board version created by the winning request and return a stale conflict to its identical retry. Commit `c360a173a93e5dda1e6305cbe093a101e9730979` adds a second strongly consistent receipt lookup before returning the stale outcome. A controlled interleaving reproduces the bug and the deployed same-key pairs verify a single durable hold and receipt. [Receipt logic](../backend/commands.py) · [Local regression](../tests/test_phase2.py) · [AWS trace](aws-trace.md)

## Polling and explicit decisions

Visible tabs poll the board about every five seconds. This was simpler for the four-day scope than maintaining a push connection and its reconnect state. Polling creates lag and extra reads. A stale, offline or pending screen blocks actions and hides departure directions. A recovered receipt describes the original write. A fresh authorized board determines which action is currently safe. [Client behavior](../frontend/src/useTrial.ts)

The planner makes a proposal. A coordinator approves it, the assigned caretaker accepts it, the volunteer confirms departure, and the caretaker records arrival. Offers expire after 15 minutes and holds last at most five minutes or until their offer expires, whichever comes first. The server enforces both deadlines. The visible coordinator can reconcile due holds, with one release event when concurrent requests race. [Deadlines](../backend/deadlines.py) · [Recovery checks](recovery-results.json)

A reduction before departure reopens the request with its original wait. After departure, the group’s places stay committed and the case enters manual review. The app gets an offline walk-in only when a caretaker reports a changed total. Trial data measures the effect of that posted change. A pilot needs operators to agree on authority, offer categories, controlled access to sensitive requests, walk-in updates, traveller escalation and safe directions. [Handoff implementation](../backend/handoff.py) · [Evidence limits](limitations.md)
