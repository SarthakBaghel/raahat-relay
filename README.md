# Raahat Relay

Raahat Relay is a winter shelter coordination simulation for WeMakeDevs × AWS Winter Hacks. It follows a fictional family while its shelter options change. The simulation uses private role invitations and synthetic cases.

The frontend runs on Amplify Hosting. API Gateway and Lambda serve the board and plan routes. DynamoDB stores the board and approval receipts. The private S3 bucket is reserved for a later source snapshot.

## Local checks

Run these commands from the repository root.

```sh
python3.13 -B -m unittest discover -s tests -v
sam validate --template-file template.yaml --lint --region ap-south-1
sam build --template-file template.yaml
npm --prefix frontend ci
npm --prefix frontend run build
```

Supply the backend origin as `VITE_API_URL` for a deployed frontend build. The Amplify and development origins must match the API's `AllowedOrigins` parameter exactly.

## Reservation API

Coordinators use `GET /v1/runs/{runId}/plan` to preview the exact allocation and compare it with nearest-first and largest-first best fit. `POST /v1/runs/{runId}/plans/approve` takes `expectedVersion` and `fingerprint` from that preview and a client-generated `Idempotency-Key` header. Both routes require a coordinator invitation for the same run. The preview also returns pending families, eligibility reasons, wait alerts and per-site capacity segments. Approval creates the whole exact batch in one transaction.

Approval checks the board version, the current grant and the absence of an existing receipt in one DynamoDB transaction. A stale approval returns `409`. If a reply is lost, reuse the exact command key, version and body. A recovered receipt describes the original approval. Read `GET /board` for the current state.

See [Phase 2 reproduction and evidence](evidence/README.md) for the deployed checks. For the read-only Phase 1 checks, use `scripts/seed_phase1.py` without `--phase2` and run `scripts/phase1_smoke.py`.

## Allocation checks

Run `python3.13 -B -m scripts.phase4_cases` for both batch examples and both staggered arrival examples. Run the unit suite for the independent enumeration, eligibility, fairness and atomic write checks. Follow the [Phase 4 verification notes](evidence/phase4-allocation.md) to repeat the deployed test.

## Requests, offers and expiry

Volunteers and coordinators can create a request using `POST /v1/runs/{runId}/groups`. Send `expectedVersion`, `size`, `requirement` and a landmark ID listed in that run. The assigned caretaker can call `PUT /v1/runs/{runId}/shelters/{shelterId}/offer` with `expectedVersion`, `offeredTotal`, `category` and the current `offerId` when replacing a prior offer. The total includes existing commitments.

The coordinator can use `POST /v1/runs/{runId}/reconcile` with `expectedVersion` to record due releases. All three routes accept the same idempotency header as approval. If a command reports `BOARD_RECONCILED`, refresh before forming a new command. See [Phase 5 verification](evidence/phase5-deadlines.md).

## Referral handoff and history

Write to `POST /v1/runs/{runId}/groups/{groupId}/actions` with `expectedVersion`, `action` and the current `referralId`. When cancelling an open group with no referral, omit `referralId`. Use the same idempotency header as approval.

| Action value | Who can use it |
| --- | --- |
| `accept`, `decline`, `arrive`, `refuse_arrival` | The assigned caretaker |
| `depart`, `cancel` | The volunteer who opened the request or a coordinator |

For `refuse_arrival`, include `reason` with value `UNABLE_TO_ADMIT`, `AT_CAPACITY`, `SITE_UNSAFE` or `OTHER`. To withdraw an offer, use the existing caretaker offer route with `action: "withdraw"`, `offerId`, `expectedVersion` and a `reason` of `SITE_CLOSED`, `SITE_UNSAFE`, `UNABLE_TO_ADMIT` or `OTHER`. A reduction uses the existing replacement-offer body.

Coordinator-only `GET /v1/runs/{runId}/events` accepts `limit` (1–50), `afterVersion` and optional `throughVersion`. Use the returned `nextAfterVersion` and `throughVersion` for a stable follow-up page. See [Phase 6 verification](evidence/phase6-handoff.md).

## Browser trial

Build the React app with `VITE_API_URL` pointing to the stack's API URL. The coordinator compares allocations, reviews dated shelter information and approves the current Raahat preview. The volunteer sees the next safe action for their case. The caretaker manages their own offers and responds to each referral separately.

The public shell opens with a private role invitation. After loading it, the app removes the fragment and polls the API while visible. If a write has an unknown outcome, the app retains the exact command for retry and refreshes the authoritative board after a receipt. The directory source remains version-pinned and read-only. See [Phase 7 browser verification](evidence/phase7-views.md).
