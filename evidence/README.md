# Evidence and reproduction

Start with the [submission writeup](../docs/submission-writeup.md) for the winter-night scenario and the [reproduction guide](../README.md) for local commands. The trial uses staged people and offers. The dated source record supplies directory context only.

| Claim | Evidence |
| --- | --- |
| The whole family waits after a withdrawal and can complete a new handoff | [Hosted rehearsal](phase10-results.json) and [recovery checks](recovery-results.json) |
| Competing approvals leave one hold and one durable receipt | [AWS paired writes and retries](concurrency-results.json) and [CloudWatch trace](aws-trace.md) |
| The allocator improves coverage in some cases and can lose in a timed counterexample | [Comparison cases](phase10-results.json), [seeded study](phase11-results.md) and [engineering decisions](engineering-decisions.md) |
| The frozen candidate passed its release checks | [Phase 14 regression](phase14-regression.md) and [recorded outcomes](phase14-regression-results.json) |
| The prototype has staged workflow evidence and open field questions | [Scripted rehearsal](usability-results.md) and [evidence limits](limitations.md) |

[AWS reproduction in your own account](../docs/reproduce-aws.md) · [Publication review](publication-review.md) · [Credits](../docs/credits.md)

## Recheck of phases 1 to 4

On 20 December 2026 IST, the deployed Mumbai API at revision `366e64b784a4` passed the fresh board, approval and planner checks. The [redacted results](phase1-4-recheck.json) separate the deployed candidate from the locally tested refinements.

| Phase | Result |
| --- | --- |
| 1 · Protected board | Health, preflight, 401, cross-run 403 and authorized reads passed. The volunteer request matched CloudWatch. Desktop and 360 px Chrome retained F4 and four people on refresh. **Physical phone refresh over mobile data remains unverified.** |
| 2 · Atomic approval | One four-place hold, one receipt and one version advance. Stale approval and changed-body reuse returned 409. Exact replay recovered the original receipt. |
| 3 · Source snapshot | The stack's pinned S3 version matched all six local records byte for byte. The server checksum, encryption, public access blocks and unsigned denial passed. No operator validation. |
| 4 · Planner | All five AWS fixtures passed. The two batches and both staggered histories matched the expected totals. The local study completed 100 cases with 20 independent exhaustive matches. |

The working tree also passed 61 unit tests, SAM lint, the frontend build and local Chrome checks. The changes tighten invitation scope, expire previews when a pinned hold comes due, show method-specific waiting details and distinguish dated source observations from retrieval times. These changes subsequently shipped as API revision `7c9cc4f8e489` and Amplify job 4. [Post-deployment results](deployment-7c9cc4f8e489.json)

### Repeat the Phase 1 mobile check

Use the stack variables from the [AWS reproduction guide](../docs/reproduce-aws.md) and a Chrome executable. Seeding creates disposable simulation records. The browser test only reads the board. Keep the temporary directory private because it contains invitations and the Chrome profile.

```sh
phase1_dir="$(mktemp -d)"
python3.13 -B -m scripts.seed_phase1 --table "$raahat_table" --web-url "$raahat_origin" \
  --profile "$raahat_profile" --region "$raahat_region" --output "$phase1_dir/invites.local.json"
python3.13 -B -m scripts.phase1_smoke --api-url "$raahat_api" --web-origin "$raahat_origin" \
  --fixture "$phase1_dir/invites.local.json"
node scripts/phase1_browser.mjs "$chrome_executable" "$phase1_dir/invites.local.json" "$phase1_dir/browser"
```

Chrome emulates a 360 px touch screen with 180 ms latency, 200,000 bytes/s download and 75,000 bytes/s upload. The test requires distinct board reads at initial load, after an uncached reload and after reconnecting. It checks that the invitation fragment clears, the family stays together on screen and write controls disable offline. A physical device on a carrier network is still required for the original exit test.

## Phase 2 evidence

The test uses a synthetic family of four and a staged four-place offer. Two coordinators preview the same version. One approval writes a hold and receipt together. The stale approval receives a conflict. Repeating the winning command returns its receipt. A changed request under that key fails. The test uses ordered requests.

## Reproduce

Run unit tests with `python3.13 -B -m unittest discover -s tests -v`. To reproduce the deployed check, use a deployed stack in your AWS account, working AWS CLI credentials and an Amplify origin configured in `AllowedOrigins`. Read the API URL, table name and log group from the SAM stack outputs. Use the build revision configured at deploy time.

```sh
raahat_test_dir="$(mktemp -d)"
python3.13 scripts/seed_phase1.py --phase2 \
  --table "$raahat_table" --web-url "$raahat_origin" \
  --profile "$raahat_profile" --region "$raahat_region" \
  --output "$raahat_test_dir/invites.local.json"

SSL_CERT_FILE=/etc/ssl/cert.pem python3.13 scripts/phase2_smoke.py \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --profile "$raahat_profile" --region "$raahat_region" \
  --invites "$raahat_test_dir/invites.local.json" \
  --output "$raahat_test_dir/phase2-result.json"
```

Run the smoke check soon after seeding. The offer lasts 15 minutes. Use a new temporary directory and fixture for another attempt. Keep the invitation file private. On a system with a working Python trust store, omit the `SSL_CERT_FILE` override. Stack deployment and the smoke run use AWS resources and may consume credits.

Expected results include a successful POST preflight, a denied foreign invitation, four places committed once, zero places available and one version increment. Strongly consistent DynamoDB reads verify one event and an unchanged state after retry. An HTTP request alias links the winning approval and its replay to CloudWatch and the durable event. When finished with a reproduction stack, revoke trial grants and clean up resources you provisioned.

## Recorded verification

- [AWS results with tested Git and deployment revisions](concurrency-results.json)
- [CloudWatch and DynamoDB receipt correlation](aws-trace.md)

## Phase 3 source validation

- [Shelter snapshot provenance and reproduction](shelter-snapshot.md)

## Phase 4 planner verification

- [Allocation methods, results and reproduction](phase4-allocation.md)
- [Measured local results and redacted AWS verification](phase4-allocation-results.json)

## Phase 5 requests, offers and expiry

- [Deadline rules and reproduction](phase5-deadlines.md)
- [Local boundary and live AWS results](phase5-deadline-results.json)

## Phase 6 referral handoff

- [Handoff and deadline test reproduction](phase6-handoff.md)
- [Deployed handoff, redacted trace and deadline results](phase6-handoff-results.json)

## Phase 7 role views

- [Role views and browser verification instructions](phase7-views.md)
- [Hosted desktop, mobile-width and recovery results](phase7-browser-results.json)

## Phase 8 rehearsals and repeatable tests

- [Hosted trial reproduction and physical phone checklist](phase8-rehearsal.md)
- [Browser handoff, refusal and local study preflight](phase8-results.json)
- [Synchronized AWS approvals and identical retries](concurrency-results.json)

## Phase 9 expiry and withdrawal recovery

- [Recovery, conflict and expiry verification instructions](phase9-recovery.md)
- [AWS results, hosted browser results and tested revisions](recovery-results.json)

## Phase 10 winter-night rehearsal

- [Hosted scenario instructions and recording method](phase10-rehearsal.md)
- [Verified walkthroughs, replay comparison and clip inventory](phase10-results.json)

## Phase 11 evidence tests

- [Results card figures and outcome summary](phase11-results.md)
- [Claim map and terminal reproduction commands](phase11-tests.md)
- [All seeded allocation cases with inputs and per-policy outcomes](allocation-results.json)
- [Paced AWS pairs](concurrency-results.json) and [recovery evidence](recovery-results.json)
- [Evidence limitations](limitations.md)

## Phase 12 coordination rehearsal

- [Participant scorecard and scripted workflow notes](usability-results.md)
- [Separate manual stand-in and hosted Relay verification, including the retest](phase12-scripted-results.json)

## Phase 13 release freeze

- [Release checks, timed rehearsal and failure evidence](phase13-freeze.md)
- [Candidate, media timing and restored backup verification](phase13-freeze-results.json)

## Phase 14 candidate regression

- [Frozen-tag checks and reproduction commands](phase14-regression.md)
- [Recorded local, deployment-identity and AWS permission checks](phase14-regression-results.json)

## Phase 16 demo

- [Final cut and playback verification](phase16-demo.md)
