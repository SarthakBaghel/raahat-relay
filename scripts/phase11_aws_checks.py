"""Run the additional protocol checks for the Phase 11 evidence package."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from scripts.phase4_aws_smoke import require
from scripts.phase4_cases import fixture
from scripts.phase5_aws_smoke import PhaseFiveSmoke, board_api
from scripts.phase6_aws_smoke import action, event_names, full_handoff, route_board
from scripts.phase9_aws_smoke import offer, parallel, seed


VERSION = "phase11-protocol-v1"


def ordered_reservation(smoke):
    now = datetime.now(timezone.utc)
    trial = smoke.seed_boards({"ordered": fixture("last-four", now)}, now)["ordered"]
    call = board_api(smoke, trial)
    preview = call("plan")
    second = call("plan", actor="coordinator-b")
    require(preview["version"] == second["version"] == 0 and preview["fingerprint"] == second["fingerprint"],
            "PREVIEW_MISMATCH")
    body = {"expectedVersion": 0, "fingerprint": preview["fingerprint"]}
    key = uuid4().hex
    original = call("plans/approve", body=body, key=key)
    conflict = call("plans/approve", 409, actor="coordinator-b", body=body)
    replay = call("plans/approve", body=body, key=key)
    confirmed, (event,) = smoke.ledger(trial[0], 1, 1)
    require(conflict["code"] == "STALE_VERSION" and replay["replayed"] and
            original["requestId"] == replay["originalRequestId"] == event["requestId"]["S"] and
            confirmed["groups"]["M"]["F4"]["M"]["status"]["S"] == "HELD", "RESERVATION_OR_RECEIPT_MISMATCH")
    return {"fixture": "last-four", "http": [200, 409, 200], "holds": 1, "events": 1, "version": 1}


def multiple_families(smoke, branch):
    initial_status = "IN_TRANSIT" if branch == "refusal" else "HELD"
    trial = seed(smoke, f"multiple-{branch}", initial_status, two_families=True)
    call = board_api(smoke, trial)
    if branch == "decline":
        action(call, "caretaker-a", "accept", 0)
        before = call("board")["groups"]["F4"]
        action(call, "caretaker-a", "decline", 1, "ref-F3", "F3")
        board = call("board")
        require(board["groups"]["F4"] == before and board["groups"]["F3"]["status"] == "OPEN" and
                board["shelters"]["A"]["usablePlaces"] == 3 and board["shelters"]["A"]["committedPlaces"] == 4,
                "DECLINE_CHANGED_UNRELATED_REFERRAL")
        require(call("plan")["eligibility"]["F3"]["A"]["reason"] == "OFFER_PREVIOUSLY_DECLINED",
                "DECLINED_OFFER_BECAME_ELIGIBLE")
        smoke.ledger(trial[0], 2, 2)
        return {"F4Status": "ACCEPTED", "F3Status": "OPEN", "committedAtA": 4, "usableAtA": 3}
    if branch == "refusal":
        before = call("board")["groups"]["F3"]
        action(call, "caretaker-a", "refuse_arrival", 0, reason="AT_CAPACITY")
        board = call("board")
        require(board["groups"]["F4"]["status"] == "REVIEW" and board["groups"]["F3"] == before and
                board["shelters"]["A"]["reviewReason"] == "REFERRAL_REVIEW" and
                board["shelters"]["A"]["usablePlaces"] == 0 and
                "accept" in call("board", actor="caretaker-a")["permittedActions"]["F3"],
                "REFUSAL_AFFECTED_UNRELATED_REFERRAL")
        action(call, "caretaker-a", "accept", 1, "ref-F3", "F3")
        smoke.ledger(trial[0], 2, 2)
        return {"F4Status": "REVIEW", "F3StillActionable": True, "availableForNewHolds": 0}
    for index, (name, referral) in enumerate((("F4", "ref-F4"), ("F3", "ref-F3"))):
        version = index * 3
        action(call, "caretaker-a", "accept", version, referral, name)
        action(call, "volunteer-a", "depart", version + 1, referral, name)
        action(call, "caretaker-a", "arrive", version + 2, referral, name)
        other = "F3" if index == 0 else "F4"
        require(call("board")["groups"][other]["status"] == ("HELD" if index == 0 else "ARRIVED"),
                "HANDOFF_CHANGED_OTHER_CASE")
    board = call("board")
    require(board["shelters"]["A"]["committedPlaces"] == 7 and
            all(board["groups"][name]["status"] == "ARRIVED" for name in ("F3", "F4")),
            "BOTH_ARRIVALS_NOT_PERSISTED")
    smoke.ledger(trial[0], 6, 6)
    return {"independentArrivals": 2, "committedAtA": 7, "eventCount": 6}


def approval_vs_withdrawal(smoke, order, record):
    trial = seed(smoke, f"approval-withdrawal-{order}", "OPEN")
    call = board_api(smoke, trial)
    original_p2 = call("board")["groups"]["P2"]
    snapshot = call("plan")
    require([row["groupId"] for row in snapshot["assignments"]] == ["F4"], "INITIAL_PREVIEW_MISSING")
    approve = {"expectedVersion": 0, "fingerprint": snapshot["fingerprint"]}
    if order == "synchronized":
        attempts = parallel(smoke, trial, [
            ("coordinator-a", "POST", "plans/approve", approve),
            ("caretaker-a", "PUT", "shelters/A/offer", {
                "action": "withdraw", "expectedVersion": 0, "offerId": "seeded-A", "reason": "SITE_CLOSED",
            }),
        ])
        record["attempts"] = attempts
        require(sorted(attempt.get("http", 0) for attempt in attempts) == [200, 409] and
                all(attempt["http"] == 200 or attempt["code"] == "STALE_VERSION" for attempt in attempts),
                "INVALID_SYNCHRONIZED_OUTCOME")
        approval_first = attempts[0]["http"] == 200
    elif order == "approval-first":
        call("plans/approve", body=approve)
        require(offer(call, "A", 0, "seeded-A", expected=409)["code"] == "STALE_VERSION", "WITHDRAWAL_NOT_STALE")
        approval_first = True
    else:
        offer(call, "A", 0, "seeded-A")
        require(call("plans/approve", 409, body=approve)["code"] == "STALE_VERSION", "APPROVAL_NOT_STALE")
        approval_first = False
    middle = call("board")
    require(middle["groups"]["F4"]["status"] == ("HELD" if approval_first else "OPEN"), "WRONG_FIRST_OUTCOME")
    if approval_first:
        offer(call, "A", 1, "seeded-A")
    current = call("board")
    names = event_names(call)
    require(current["groups"]["F4"]["status"] == "OPEN" and current["groups"]["P2"] == original_p2 and
            current["shelters"]["A"]["committedPlaces"] == 0 and current["shelters"]["A"]["usablePlaces"] == 0 and
            names == (["APPROVE_PLAN"] if approval_first else []) + ["WITHDRAW_OFFER"], "WRONG_FINAL_OUTCOME")
    smoke.ledger(trial[0], len(names), len(names))
    record.update(first="approval" if approval_first else "withdrawal", conflictHttp=409,
                  finalStatus="OPEN", finalCommittedAtA=0, p2Unchanged=True, events=names)


def fairness(smoke):
    now = datetime.now(timezone.utc)
    run = smoke.seed_boards({"fairness": fixture("fairness", now)}, now)["fairness"]
    call = board_api(smoke, run)
    before = smoke.ledger(run[0], 0, 0)
    first = call("plan")
    wait, = first["pending"]
    again, = call("plan")["pending"]
    require(wait["groupId"] == "F4" and wait["waitSeconds"] >= 1200 and wait["olderWaitAlert"] and
            wait["originalRequestedAt"] == again["originalRequestedAt"] and
            wait["reason"] == "ELIGIBLE_WAITING_IN_PLAN" and wait["verifiedTradeOff"]["peopleInEitherOption"] == 4 and
            smoke.ledger(run[0], 0, 0) == before, "WAIT_WARNING_OR_READ_ONLY_MISMATCH")
    offer(call, "A", 0, "offer-A", 8)
    fresh = call("plan")
    require(len(fresh["assignments"]) == 3 and not fresh["pending"], "STALE_WARNING_SURVIVED_FRESH_PLAN")
    return {"observedWaitSeconds": wait["waitSeconds"], "peopleOnEitherSide": 4, "readOnlyUntilOfferUpdate": True,
            "newerGroups": wait["verifiedTradeOff"]["newerGroupIds"], "freshOfferClearedWarning": True}


def empty_inputs_and_permissions(smoke):
    now = datetime.now(timezone.utc)
    boards = {"empty": route_board("empty", now), "held": route_board("held", now, "HELD")}
    boards["held"]["groups"]["F4"]["creatorId"] = "another-volunteer"
    trials = smoke.seed_boards(boards, now)
    outcomes = {}
    for name, trial in trials.items():
        call = board_api(smoke, trial)
        preview = call("plan")
        require(not preview["assignments"], "EXPECTED_EMPTY_PREVIEW")
        rejected = call("plans/approve", 409, body={"expectedVersion": 0, "fingerprint": preview["fingerprint"]})
        require(rejected["code"] == "PLAN_CHANGED", "EMPTY_PREVIEW_ACCEPTED")
        invalid = call("groups", 422, actor="volunteer-a", body={
            "expectedVersion": 0, "size": 0, "requirement": "FAMILY", "landmarkId": "market-square",
        })
        require(invalid["code"] == "INVALID_GROUP", "ZERO_SIZE_ACCEPTED")
        if name == "held":
            scoped = call("board", actor="volunteer-a")
            denied = action(call, "volunteer-a", "cancel", 0, None, expected=403)
            require("F4" not in scoped["groups"] and denied["code"] == "GROUP_FORBIDDEN", "FOREIGN_VOLUNTEER_ACCESS")
        else:
            foreign = smoke.http(f"/v1/runs/{trial[0]}/board", 403, token=trials["held"][1]["coordinator-a"])
            require(foreign["code"] == "RUN_FORBIDDEN", "CROSS_RUN_ACCESS")
        smoke.ledger(trial[0], 0, 0)
        outcomes[name] = {"emptyApprovalHttp": 409, "zeroSizeHttp": 422, "foreignScopeHttp": 403, "events": 0}
    return outcomes


def revoked_receipt(smoke):
    now = datetime.now(timezone.utc)
    trial = seed(smoke, "revoked-receipt", "HELD")
    call = board_api(smoke, trial)
    key = uuid4().hex
    first = action(call, "caretaker-a", "accept", 0, key=key)
    offer(call, "A", 1, "seeded-A")
    replay = action(call, "caretaker-a", "accept", 0, key=key)
    require(replay["replayed"] and replay["originalRequestId"] == first["requestId"] and
            call("board")["groups"]["F4"]["status"] == "OPEN", "HISTORICAL_ACCEPTANCE_CHANGED_STATE")
    before = smoke.ledger(trial[0], 2, 2)
    digest = sha256(trial[1]["caretaker-a"].encode()).hexdigest()
    updated = smoke.aws("dynamodb", "update-item", "--table-name", smoke.args.table,
              "--key", json.dumps({"PK": {"S": "AUTH#" + digest}, "SK": {"S": "GRANT"}}),
              "--condition-expression", "runId = :run AND expiresAt > :now",
              "--update-expression", "SET revoked = :yes", "--return-values", "UPDATED_NEW",
              "--expression-attribute-values", json.dumps({
                  ":run": {"S": trial[0]}, ":now": {"S": now.isoformat()}, ":yes": {"BOOL": True},
              }))
    require(updated["Attributes"]["revoked"]["BOOL"], "TEST_GRANT_NOT_REVOKED")
    denied = action(call, "caretaker-a", "accept", 0, expected=401, key=key)
    require(denied["code"] == "AUTH_INVALID" and smoke.ledger(trial[0], 2, 2) == before,
            "REVOKED_GRANT_READ_HISTORY_OR_CHANGED_STATE")
    return {"historicalVersion": 1, "currentVersion": 2, "revokedReplayHttp": 401, "ledgerUnchanged": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("api", "origin", "table", "log-group", "revision", "source-revision"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--only", nargs="+")
    args = parser.parse_args()
    smoke = PhaseFiveSmoke(args)
    require(smoke.http("/v1/health", 200)["revision"] == args.revision, "UNEXPECTED_DEPLOYMENT_REVISION")
    checks = {
        "orderedReservation": lambda row: row.update(ordered_reservation(smoke)),
        **{f"multiple-{branch}": (lambda row, branch=branch: row.update(multiple_families(smoke, branch)))
           for branch in ("decline", "both-arrive", "refusal")},
        **{f"approval-vs-withdrawal-{order}": (lambda row, order=order: approval_vs_withdrawal(smoke, order, row))
           for order in ("withdrawal-first", "approval-first", "synchronized")},
        "fairness": lambda row: row.update(fairness(smoke)),
        "emptyAndPermissions": lambda row: row.update(empty_inputs_and_permissions(smoke)),
        "revokedReceipt": lambda row: row.update(revoked_receipt(smoke)),
        "handoff": lambda row: row.update(full_handoff(smoke, seed_journey(smoke))),
    }
    if args.only and set(args.only) - checks.keys():
        parser.error("Unknown check. Choose from " + ", ".join(checks))
    report = {"environment": "Deployed AWS API", "region": args.region, "fixtureVersion": VERSION,
              "deploymentRevision": args.revision, "sourceRevision": args.source_revision, "checks": {}}
    for name, action_ in checks.items():
        if args.only and name not in args.only:
            continue
        result = report["checks"][name] = {"passed": False}
        try:
            action_(result)
        except (RuntimeError, OSError, KeyError, ValueError) as error:
            message = str(error)
            result["failure"] = message if message.isupper() and message.replace("_", "").isalnum() else type(error).__name__
            print(f"{name}: {result['failure']}", flush=True)
        else:
            result["passed"] = True
            print(f"{name}: PASS", flush=True)
        report["checkedAtUtc"] = datetime.now(timezone.utc).isoformat()
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    return int(not all(row["passed"] for row in report["checks"].values()))


def seed_journey(smoke):
    now = datetime.now(timezone.utc)
    return smoke.seed_boards({"journey": route_board("journey", now)}, now)["journey"]


if __name__ == "__main__":
    raise SystemExit(main())
