"""Verify Phase 9 recovery and concurrency against the deployed AWS API."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from scripts.phase4_aws_smoke import require
from scripts.phase5_aws_smoke import PhaseFiveSmoke, board_api, expiry_flows
from scripts.phase6_aws_smoke import action, event_names, live_boundaries, replacement_flow, route_board
from scripts.reservation_races import send


FIXTURE_VERSION = "phase9-recovery-v1"


def offer(call, site, version, previous, total=None, expected=200, key=None):
    body = {"expectedVersion": version}
    if previous:
        body["offerId"] = previous
    body.update({"action": "withdraw", "reason": "SITE_CLOSED"} if total is None
                else {"offeredTotal": total, "category": "FAMILY"})
    return call(f"shelters/{site}/offer", expected, actor=f"caretaker-{site.lower()}",
                method="PUT", body=body, key=key)


def board_fixture(name, now, status, **options):
    board = route_board(name, now, status or "HELD", **options)
    if status == "OPEN":
        board["groups"]["F4"]["status"] = "OPEN"
        board["groups"]["F4"].pop("referral")
    board["shelters"]["C"] = {
        **board["shelters"]["A"], "offerId": "pinned-C", "offeredTotal": 2,
        "validUntil": (now + timedelta(minutes=10)).isoformat(),
    }
    board["groups"]["P2"]["referral"].update(shelterId="C", offerId="pinned-C")
    board["shelters"]["B"].update(
        offerStatus="ACTIVE", offerId="expired-B", offeredTotal=6,
        confirmedAt=(now - timedelta(minutes=18)).isoformat(), validUntil=(now - timedelta(minutes=3)).isoformat(),
    )
    return board


def seed(smoke, name, status, **options):
    now = datetime.now(timezone.utc)
    return smoke.seed_boards({name: board_fixture(name, now, status, **options)}, now)[name]


def parallel(smoke, trial, commands):
    run, grants = trial
    gate = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        issued = [
            pool.submit(send, smoke.args.api, smoke.args.origin, f"/v1/runs/{run}/{path}",
                        grants[actor], uuid4().hex, json.dumps(body).encode(), gate, method)
            for actor, method, path, body in commands
        ]
        responses = [future.result() for future in issued]
    return [{**{key: value for key, value in receipt.items() if key != "requestId"},
             "requestAlias": smoke.alias(receipt["requestId"]) if receipt.get("requestId") else None,
             "code": data.get("code")} for receipt, data in responses]


def state(call):
    board = call("board")
    group = board["groups"]["F4"]
    site = board["shelters"]["A"]
    return {
        "version": board["version"], "status": group["status"],
        "shelter": (group.get("referral") or {}).get("shelterId"),
        "originalRequestTime": group["createdAt"],
        "offeredAtA": site["offeredTotal"], "committedAtA": site["committedPlaces"],
        "usableAtA": site["usablePlaces"], "shortfallAtA": site["shortfallPlaces"],
        "p2": board["groups"]["P2"],
    }


def transitions(smoke, departed_first):
    name = "departure-first" if departed_first else "withdrawal-first"
    trial = seed(smoke, name, "ACCEPTED")
    call = board_api(smoke, trial)
    before = state(call)
    key = uuid4().hex
    if departed_first:
        action(call, "volunteer-a", "depart", 0)
        stale = offer(call, "A", 0, "seeded-A", expected=409)
        require(stale["code"] == "STALE_VERSION" and state(call)["status"] == "IN_TRANSIT",
                "STALE_WITHDRAWAL_CHANGED_STATE")
        winning_version = 1
    else:
        winning_version = 0
    result = offer(call, "A", winning_version, "seeded-A", key=key)
    if not departed_first:
        blocked = action(call, "volunteer-a", "depart", 0, expected=409)
        require(blocked["code"] in {"REFERRAL_CHANGED", "STALE_VERSION"}, "STALE_DEPARTURE_SUCCEEDED")
    retried = offer(call, "A", winning_version, "seeded-A", key=key)
    after = state(call)
    require(retried["replayed"] and retried["originalRequestId"] == result["requestId"], "WITHDRAW_REPLAY_MISMATCH")
    require(after["status"] == ("REVIEW" if departed_first else "OPEN") and
            after["committedAtA"] == (4 if departed_first else 0) and after["usableAtA"] == 0 and
            after["p2"] == before["p2"] and after["originalRequestTime"] == before["originalRequestTime"],
            "WITHDRAW_FINAL_STATE_MISMATCH")
    events = event_names(call)
    require(events == (["DEPART_REFERRAL"] if departed_first else []) + ["WITHDRAW_OFFER"], "WITHDRAW_EVENT_MISMATCH")
    smoke.ledger(trial[0], winning_version + 1, winning_version + 1)
    return {"first": name, "staleHttp": 409, "events": events, "withdrawalReceiptReplayed": True,
            "before": redacted_state(before), "after": redacted_state(after), "originalWaitPreserved": True,
            "p2Unchanged": True}


def redacted_state(row):
    return {key: value for key, value in row.items() if key not in {"p2", "originalRequestTime"}}


def synchronized_withdrawal(smoke, observation):
    trial = seed(smoke, "synchronized-departure-withdrawal", "ACCEPTED")
    call = board_api(smoke, trial)
    before = state(call)
    pair = parallel(smoke, trial, [
        ("volunteer-a", "POST", "groups/F4/actions", {"action": "depart", "expectedVersion": 0, "referralId": "ref-F4"}),
        ("caretaker-a", "PUT", "shelters/A/offer", {"action": "withdraw", "reason": "SITE_CLOSED",
                                                 "expectedVersion": 0, "offerId": "seeded-A"}),
    ])
    observation["attempts"] = pair
    require(sorted(attempt.get("http", 0) for attempt in pair) == [200, 409], "EXPECTED_ONE_CONFLICT")
    current = state(call)
    departed = pair[0]["http"] == 200
    require(current["status"] == ("IN_TRANSIT" if departed else "OPEN") and current["version"] == 1,
            "SYNCHRONIZED_WITHDRAWAL_ILLEGAL_STATE")
    smoke.ledger(trial[0], 1, 1)
    if departed:
        offer(call, "A", 1, "seeded-A")
    final = state(call)
    names = event_names(call)
    require(names == (["DEPART_REFERRAL"] if departed else []) + ["WITHDRAW_OFFER"] and
            final["p2"] == before["p2"] and final["committedAtA"] == (4 if departed else 0),
            "SYNCHRONIZED_WITHDRAWAL_LEDGER_MISMATCH")
    observation.update(first="departure" if departed else "withdrawal", after=redacted_state(final),
                       events=names, p2Unchanged=True)


def synchronized_cleanup(smoke, observation):
    expired = datetime.now(timezone.utc) - timedelta(seconds=2)
    trial = seed(smoke, "synchronized-expiry", "HELD", hold_end=expired, two_families=True)
    call = board_api(smoke, trial)
    initial, _ = smoke.ledger(trial[0], 0, 0)
    projection = call("board")
    require(projection["expiryCleanupPending"] and all(projection["groups"][name]["status"] == "OPEN"
            for name in ("F3", "F4")), "EXPIRY_PROJECTION_MISMATCH")
    pair = parallel(smoke, trial, [
        (actor, "POST", "reconcile", {"expectedVersion": 0}) for actor in ("coordinator-a", "coordinator-b")
    ])
    observation["attempts"] = pair
    require(sorted(attempt.get("http", 0) for attempt in pair) == [200, 409], "EXPECTED_ONE_RECONCILIATION")
    stored, (event,) = smoke.ledger(trial[0], 1, 1)
    released = {row["M"]["groupId"]["S"]: row["M"]["reason"]["S"] for row in event["changes"]["L"]}
    require(released == {"F3": "HOLD_EXPIRED", "F4": "HOLD_EXPIRED"} and
            stored["groups"]["M"]["P2"] == initial["groups"]["M"]["P2"], "EXPIRY_DUPLICATED_OR_CHANGED_PROTECTED")
    require(all("referral" not in stored["groups"]["M"][name]["M"] for name in released), "EXPIRED_REFERRAL_RETAINED")
    noop = call("reconcile", body={"expectedVersion": 1})
    require(not noop["outcome"]["releasedGroupIds"], "NOOP_RECONCILIATION_RELEASED_AGAIN")
    smoke.ledger(trial[0], 1, 1)
    observation.update(released=released, boardVersion=1, eventCount=1, newCommandNoop=True, p2Unchanged=True)


def reduction(smoke, prior_status, total):
    trial = seed(smoke, f"reduction-{prior_status}-{total}", prior_status)
    call = board_api(smoke, trial)
    before = state(call)
    key = uuid4().hex
    result = offer(call, "A", 0, "seeded-A", total, key=key)
    retried = offer(call, "A", 0, "seeded-A", total, key=key)
    stale = offer(call, "A", 1, "seeded-A", total, expected=409)
    after = state(call)
    departed = prior_status == "IN_TRANSIT"
    require(retried["replayed"] and retried["originalRequestId"] == result["requestId"] and
            stale["code"] == "OFFER_CHANGED", "REDUCTION_REPLAY_OR_STALE_CHECK_FAILED")
    require(after["status"] == ("REVIEW" if departed else "OPEN") and
            after["shortfallAtA"] == (4 - total if departed else 0) and
            after["committedAtA"] == (4 if departed else 0) and after["usableAtA"] == (0 if departed else total) and
            after["originalRequestTime"] == before["originalRequestTime"] and after["p2"] == before["p2"],
            "REDUCTION_STATE_MISMATCH")
    require(not call("plan")["assignments"], "REDUCTION_SILENTLY_REROUTED_FAMILY")
    smoke.ledger(trial[0], 1, 1)
    return {"before": redacted_state(before), "after": redacted_state(after),
            "p2Unchanged": True, "originalWaitPreserved": True, "exactRetryReplayed": True, "staleTargetHttp": 409}


def refusal(smoke):
    trial = seed(smoke, "withdrawal-before-approval-and-refusal", "OPEN")
    call = board_api(smoke, trial)
    before = state(call)
    first = call("plan")
    require(len(first["assignments"]) == 1, "INITIAL_PREVIEW_MISSING")
    offer(call, "A", 0, "seeded-A")
    rejected = call("plans/approve", 409, body={"expectedVersion": 0, "fingerprint": first["fingerprint"]})
    current = call("plan")
    reasons = {site: row["reason"] for site, row in current["eligibility"]["F4"].items()}
    require(not current["assignments"] and reasons == {"A": "OFFER_WITHDRAWN", "B": "OFFER_EXPIRED",
                                                       "C": "INSUFFICIENT_PLACES"}, "REFUSAL_REASONS_MISMATCH")
    latest = state(call)
    require(latest["p2"] == before["p2"] and latest["originalRequestTime"] == before["originalRequestTime"],
            "ORIGINAL_WAIT_OR_ARRIVAL_CHANGED")
    require(rejected["code"] == "STALE_VERSION" and not call("board", actor="volunteer-a")["permittedActions"]["F4"].count("depart"),
            "REFUSAL_PERMITTED_DEPARTURE")
    offer(call, "B", 1, "expired-B", 3)
    require(not call("plan")["assignments"], "INSUFFICIENT_REPLACEMENT_APPROVED")
    b = call("board")["shelters"]["B"]
    offer(call, "B", 2, b["offerId"], 4)
    replacement = call("plan")
    require([row["shelterId"] for row in replacement["assignments"]] == ["B"], "SUFFICIENT_REPLACEMENT_MISSING")
    smoke.ledger(trial[0], 3, 3)
    return {"oldPreviewHttp": 409, "reasons": reasons, "originalWaitPreserved": True,
            "p2Unchanged": True, "threePlacesRejected": True, "fourPlacesProposed": True}


def historical_approval(smoke):
    trial = seed(smoke, "historical-approval-after-refusal", "OPEN")
    call = board_api(smoke, trial)
    preview = call("plan")
    body = {"expectedVersion": 0, "fingerprint": preview["fingerprint"]}
    key = uuid4().hex
    accepted = call("plans/approve", body=body, key=key)
    offer(call, "A", 1, "seeded-A")
    rejection = call("plans/approve", 409, body=body)
    replay = call("plans/approve", body=body, key=key)
    current = call("board", actor="volunteer-a")
    require(rejection["code"] == "STALE_VERSION" and replay["replayed"] and
            replay["originalRequestId"] == accepted["requestId"] and replay["resultingVersion"] == 1 and
            current["version"] == 2 and current["groups"]["F4"]["status"] == "OPEN" and
            "depart" not in current["permittedActions"]["F4"], "HISTORICAL_APPROVAL_RESTORED_CLOSED_HOLD")
    smoke.ledger(trial[0], 2, 2)
    return {"newKeyForOldPreviewHttp": 409, "oldKeyReturnedHistoricalVersion": 1, "currentVersion": 2,
            "holdsRestored": False}


def lost_acceptance(smoke):
    trial = seed(smoke, "lost-acceptance-response", "HELD")
    call = board_api(smoke, trial)
    key = uuid4().hex
    acceptance = action(call, "caretaker-a", "accept", 0, key=key)
    offer(call, "A", 1, "seeded-A")
    replay = action(call, "caretaker-a", "accept", 0, key=key)
    before_replacement = call("board", actor="volunteer-a")
    require(replay["replayed"] and replay["originalRequestId"] == acceptance["requestId"] and
            replay["resultingVersion"] == 1 and before_replacement["groups"]["F4"]["status"] == "OPEN",
            "HISTORICAL_ACCEPTANCE_CHANGED_CURRENT_STATE")
    offer(call, "B", 2, "expired-B", 4)
    plan = call("plan")
    approval = call("plans/approve", body={"expectedVersion": 3, "fingerprint": plan["fingerprint"]})
    hold, = approval["outcome"]["holds"]
    again = action(call, "caretaker-a", "accept", 0, key=key)
    current = call("board", actor="volunteer-a")
    a_scope = call("board", actor="caretaker-a")
    require(again["replayed"] and current["groups"]["F4"]["status"] == "HELD"
            and "depart" not in current["permittedActions"]["F4"] and "F4" not in a_scope["groups"]
            and hold["shelterId"] == "B" and hold["referralId"] != "ref-F4", "HISTORICAL_REPLAY_LEAKED_REASSIGNMENT")
    smoke.ledger(trial[0], 4, 4)
    return {"historicalAcceptanceVersion": 1, "currentVersion": 4, "currentStatus": "HELD",
            "freshAcceptanceRequired": True, "oldCaretakerCannotSeeReplacement": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("api", "origin", "table", "log-group", "revision"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--only", help="Run one named check on a fresh trial.")
    args = parser.parse_args()
    smoke = PhaseFiveSmoke(args)
    require(smoke.http("/v1/health", 200)["revision"] == args.revision, "UNEXPECTED_DEPLOYMENT_REVISION")
    report = {"environment": "Deployed AWS API", "deploymentRevision": args.revision, "fixtureVersion": FIXTURE_VERSION,
              "region": args.region, "checks": {}}
    checks = {
        "orderedWithdrawalFirst": lambda result: result.update(transitions(smoke, False)),
        "orderedDepartureFirst": lambda result: result.update(transitions(smoke, True)),
        "synchronizedDepartureAndWithdrawal": lambda result: synchronized_withdrawal(smoke, result),
        "synchronizedExpiry": lambda result: synchronized_cleanup(smoke, result),
        **{f"reduction-{status}-{total}": (lambda result, status=status, total=total:
                                            result.update(reduction(smoke, status, total)))
           for status, total in (("HELD", 3), ("ACCEPTED", 3), ("IN_TRANSIT", 3), ("IN_TRANSIT", 2))},
        "withdrawalBeforeApprovalAndRefusal": lambda result: result.update(refusal(smoke)),
        "historicalApprovalAfterRefusal": lambda result: result.update(historical_approval(smoke)),
        "historicalAcceptance": lambda result: result.update(lost_acceptance(smoke)),
        "replacementHandoff": lambda result: result.update(replacement_flow(smoke)),
        "expiredOffersAndHolds": lambda result: result.update(expiry_flows(smoke)),
        "liveDeadlineBoundaries": lambda result: result.update(live_boundaries(smoke)),
    }
    failed = 0
    if args.only and args.only not in checks:
        parser.error("Unknown check. Choose " + ", ".join(checks))
    for name, verify in checks.items():
        if args.only and name != args.only:
            continue
        result = report["checks"][name] = {"passed": False}
        try:
            verify(result)
        except (RuntimeError, KeyError, ValueError, OSError) as exc:
            failed += 1
            # AWS CLI diagnostics can contain resource names. Keep saved failures redacted.
            message = str(exc)
            result["failure"] = message if message.isupper() and message.replace("_", "").isalnum() else type(exc).__name__
            print(f"{name}: {message}", flush=True)
        else:
            result["passed"] = True
            print(f"{name}: PASS", flush=True)
        report["checkedAtUtc"] = datetime.now(timezone.utc).isoformat()
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    return bool(failed)


if __name__ == "__main__":
    raise SystemExit(main())
