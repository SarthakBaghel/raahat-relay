"""Verify the deployed handoff, capacity rules and deadline guards on AWS."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import time
from uuid import uuid4

from scripts.phase4_aws_smoke import require
from scripts.phase5_aws_smoke import PhaseFiveSmoke, board_api, synthetic_board


def event_names(call):
    return [event["operation"] for event in call("events")["events"]]


def action(call, actor, name, version, referral="ref-F4", group="F4", expected=200, key=None, **extras):
    payload = {"action": name, "expectedVersion": version, **extras}
    if referral is not None:
        payload["referralId"] = referral
    return call(f"groups/{group}/actions", expected, actor=actor, body=payload, key=key)


def withdrawal(call, version, expected=200):
    return call("shelters/A/offer", expected, actor="caretaker-a", method="PUT", body={
        "action": "withdraw", "expectedVersion": version, "offerId": "seeded-A", "reason": "SITE_CLOSED",
    })


def route_board(name, now, status=None, hold_end=None, offer_end=None, two_families=False):
    board = synthetic_board("normal", now)
    board["scenarioId"] = name
    if status is None:
        return board
    offer_end = offer_end or now + timedelta(minutes=10)
    hold_end = hold_end or now + timedelta(minutes=4)
    board["shelters"]["A"].update(
        offerId="seeded-A", offerStatus="ACTIVE", offeredTotal=7 if two_families else 4,
        confirmedAt=(offer_end - timedelta(minutes=15)).isoformat(), validUntil=offer_end.isoformat(),
    )
    group = {
        "creatorId": "volunteer-a", "landmarkId": "market-square", "requirement": "FAMILY", "size": 4,
        "status": status, "createdAt": (now - timedelta(minutes=2)).isoformat(), "declinedOfferIds": [],
        "referral": {"referralId": "ref-F4", "shelterId": "A", "offerId": "seeded-A",
                     "heldAt": (hold_end - timedelta(minutes=5)).isoformat(), "holdUntil": hold_end.isoformat()},
    }
    if status in {"ACCEPTED", "IN_TRANSIT"}:
        group["referral"]["acceptedAt"] = (now - timedelta(seconds=30)).isoformat()
    if status == "IN_TRANSIT":
        group["referral"]["departedAt"] = (now - timedelta(seconds=10)).isoformat()
    board["groups"]["F4"] = group
    board["groups"]["P2"] = {
        **group, "status": "ARRIVED", "size": 2,
        "referral": {"referralId": "ref-P2", "shelterId": "B", "offerId": "old-B", "arrivedAt": now.isoformat()},
    }
    if two_families:
        board["groups"]["F3"] = {
            **group, "size": 3, "status": "HELD",
            "referral": {**group["referral"], "referralId": "ref-F3"},
        }
    return board


def full_handoff(smoke, trial):
    run, _ = trial
    call = board_api(smoke, trial)
    created = call("groups", actor="volunteer-a", body={
        "expectedVersion": 0, "size": 4, "requirement": "FAMILY", "landmarkId": "market-square",
    })
    group = created["outcome"]["groupId"]
    preflight = smoke.preflight(f"/v1/runs/{run}/groups/{group}/actions", method="POST")
    call("shelters/A/offer", actor="caretaker-a", method="PUT",
         body={"expectedVersion": 1, "offeredTotal": 4, "category": "FAMILY"})
    preview = call("plan")
    approval = call("plans/approve", body={"expectedVersion": 2, "fingerprint": preview["fingerprint"]})
    ref = approval["outcome"]["holds"][0]["referralId"]
    usable = [call("board")["shelters"]["A"]["usablePlaces"]]
    require(action(call, "volunteer-a", "depart", 3, ref, group, 409)["code"] == "INVALID_TRANSITION",
            "Early departure was not rejected")
    require(action(call, "caretaker-a", "arrive", 3, ref, group, 409)["code"] == "INVALID_TRANSITION",
            "Premature arrival was not rejected")
    require(action(call, "caretaker-b", "accept", 3, ref, group, 403)["code"] == "GROUP_FORBIDDEN",
            "Wrong caretaker was not rejected")
    require(action(call, "caretaker-a", "accept", 3, "stale-ref", group, 409)["code"] == "REFERRAL_CHANGED",
            "Stale referral was not rejected")
    accepted = action(call, "caretaker-a", "accept", 3, ref, group)
    usable.append(call("board")["shelters"]["A"]["usablePlaces"])
    departed = action(call, "volunteer-a", "depart", 4, ref, group)
    usable.append(call("board")["shelters"]["A"]["usablePlaces"])
    key = uuid4().hex
    arrived = action(call, "caretaker-a", "arrive", 5, ref, group, key=key)
    usable.append(call("board")["shelters"]["A"]["usablePlaces"])
    require(action(call, "caretaker-a", "arrive", 6, ref, group, 409)["code"] == "INVALID_TRANSITION",
            "Duplicate arrival under a fresh key was accepted")
    replay = action(call, "caretaker-a", "arrive", 5, ref, group, key=key)
    require(replay["replayed"] and replay["outcome"] == arrived["outcome"]
            and replay["originalRequestId"] == arrived["requestId"], "Arrival receipt did not replay")
    require([accepted["outcome"]["status"], departed["outcome"]["status"], arrived["outcome"]["status"]]
            == ["ACCEPTED", "IN_TRANSIT", "ARRIVED"] and usable == [0, 0, 0, 0], "Invalid handoff or released arrival capacity")
    for role in ("volunteer-a", "caretaker-a", "caretaker-b"):
        require(call("events", 403, actor=role)["code"] == "ROLE_FORBIDDEN", "Non-coordinator read history")
    first = call("events?limit=2")
    require([row["version"] for row in first["events"]] == [1, 2] and first["nextAfterVersion"] == 2, "History page")
    rest = call(f'events?afterVersion=2&throughVersion={first["throughVersion"]}')
    history = first["events"] + rest["events"]
    names = [row["operation"] for row in history]
    require(names == ["CREATE_GROUP", "UPDATE_OFFER", "APPROVE_PLAN", "ACCEPT_REFERRAL", "DEPART_REFERRAL", "CONFIRM_ARRIVAL"],
            "Unexpected full handoff ledger")
    require(rest["nextAfterVersion"] is None and all(
        not {"payloadHash", "responseSummary", "actorId", "SK"} & row.keys() for row in history
    ), "History exposed private receipt metadata")
    state, _ = smoke.ledger(run, 6, 6)
    require(state["groups"]["M"][group]["M"]["status"]["S"] == "ARRIVED", "Arrival not persisted")
    return {
        "postPreflight": preflight, "peopleArrived": 4, "usableAtEachStep": usable, "eventSequence": names,
        "earlyDepartureHttp": 409, "prematureArrivalHttp": 409, "duplicateArrivalHttp": 409,
        "wrongCaretakerHttp": 403, "staleReferralHttp": 409, "historyDeniedRoles": 3, "historyPagination": True,
        "arrivalTrace": [smoke.trace(arrived, 200, replayed=False, operation="action"),
                         smoke.trace(replay, 200, replayed=True, operation="action")],
    }


def recovery_flows(smoke, trials):
    outcomes = {}
    trial = trials["two-families"]
    call = board_api(smoke, trial)
    action(call, "caretaker-a", "accept", 0)
    before, _ = smoke.ledger(trial[0], 1, 1)
    declined = action(call, "caretaker-a", "decline", 1, "ref-F3", "F3")
    after, _ = smoke.ledger(trial[0], 2, 2)
    require(declined["outcome"]["status"] == "OPEN" and declined["outcome"]["capacity"]["usablePlaces"] == 3
            and after["groups"]["M"]["F4"] == before["groups"]["M"]["F4"], "Per-family decisions affected F4")
    require(call("plan")["eligibility"]["F3"]["A"]["reason"] == "OFFER_PREVIOUSLY_DECLINED", "Decline exclusion absent")
    outcomes["twoFamilies"] = {"F4": "ACCEPTED", "F3": "OPEN", "committed": 4, "usable": 3}

    call = board_api(smoke, trials["repeat-decline"])
    action(call, "caretaker-a", "decline", 0)
    new_offer = call("shelters/B/offer", actor="caretaker-b", method="PUT", body={
        "expectedVersion": 1, "offeredTotal": 6, "category": "FAMILY",
    })["outcome"]
    preview = call("plan")
    selected, = preview["assignments"]
    require(selected["shelterId"] == "B", "Expected B after A declined")
    approved = call("plans/approve", body={"expectedVersion": 2, "fingerprint": preview["fingerprint"]})
    second_referral, = approved["outcome"]["holds"]
    action(call, "caretaker-b", "decline", 3, second_referral["referralId"])
    after = call("plan")
    require(not after["assignments"] and all(
        after["eligibility"]["F4"][site]["reason"] == "OFFER_PREVIOUSLY_DECLINED" for site in ("A", "B")
    ), "A later decline dropped an earlier exclusion")
    call("shelters/B/offer", actor="caretaker-b", method="PUT", body={
        "expectedVersion": 4, "offerId": new_offer["offerId"], "offeredTotal": 6, "category": "FAMILY",
    })
    eligible = call("plan")["assignments"]
    require([row["shelterId"] for row in eligible] == ["B"], "A fresh offer did not clear only its own exclusion")
    outcomes["repeatedDeclines"] = {"bothSitesExcludedAfterDeclines": True, "eligibleAfterRefresh": "B"}

    for branch, departed in (("walk-in-before", False), ("walk-in-after", True)):
        trial = trials[branch]
        call = board_api(smoke, trial)
        original, _ = smoke.ledger(trial[0], 0, 0)
        reduction = {"expectedVersion": 0, "offerId": "seeded-A", "offeredTotal": 3, "category": "FAMILY"}
        key = uuid4().hex
        updated = call("shelters/A/offer", actor="caretaker-a", method="PUT", body=reduction, key=key)["outcome"]
        current, _ = smoke.ledger(trial[0], 1, 1)
        group = current["groups"]["M"]["F4"]["M"]
        require(group["status"]["S"] == ("REVIEW" if departed else "OPEN"), "Incorrect capacity reduction transition")
        require(updated["shortfallPlaces"] == int(departed) and updated["usablePlaces"] == (0 if departed else 3)
                and updated["committedPlaces"] == (4 if departed else 0), "Incorrect protected capacity")
        require(current["groups"]["M"]["P2"] == original["groups"]["M"]["P2"]
                and group["createdAt"] == original["groups"]["M"]["F4"]["M"]["createdAt"], "Changed P2 or original wait")
        require("referral" not in call("board", actor="volunteer-a")["groups"]["F4"], "Obsolete directions exposed")
        require(call("shelters/A/offer", actor="caretaker-a", method="PUT", body=reduction, key=key)["replayed"],
                "Reduction retry failed")
        smoke.ledger(trial[0], 1, 1)
        outcomes[branch] = {"status": group["status"]["S"], "committed": updated["committedPlaces"],
                            "usable": updated["usablePlaces"], "shortfall": updated["shortfallPlaces"]}

    for branch, departed in (("withdraw-before", False), ("withdraw-after", True)):
        trial = trials[branch]
        call = board_api(smoke, trial)
        if departed:
            action(call, "volunteer-a", "depart", 0)
            require(withdrawal(call, 0, 409)["code"] == "STALE_VERSION", "Stale withdrawal was accepted")
            withdrawn = withdrawal(call, 1)
        else:
            withdrawn = withdrawal(call, 0)
            require(action(call, "volunteer-a", "depart", 0, expected=409)["code"] == "REFERRAL_CHANGED",
                    "Old departure survived withdrawal")
        current = call("board", actor="volunteer-a")
        status = "REVIEW" if departed else "OPEN"
        require(current["groups"]["F4"]["status"] == status and "referral" not in current["groups"]["F4"],
                "Wrong withdrawal outcome or obsolete destination")
        require(withdrawn["outcome"]["committedPlaces"] == (4 if departed else 0), "Wrong withdrawal commitment")
        smoke.ledger(trial[0], 2 if departed else 1, 2 if departed else 1)
        outcomes[branch] = {"status": status, "committed": withdrawn["outcome"]["committedPlaces"]}

    call = board_api(smoke, trials["refusal"])
    require(action(call, "caretaker-b", "refuse_arrival", 0, expected=403, reason="AT_CAPACITY")["code"]
            == "GROUP_FORBIDDEN", "Wrong caretaker reported refusal")
    refused = action(call, "caretaker-a", "refuse_arrival", 0, reason="AT_CAPACITY")["outcome"]
    require(refused["status"] == "REVIEW" and refused["capacity"]["reviewReason"] == "REFERRAL_REVIEW",
            "Refusal failed to block site")
    action(call, "caretaker-a", "accept", 1, "ref-F3", "F3")
    arrived = action(call, "caretaker-a", "arrive", 2)["outcome"]
    require(arrived["status"] == "ARRIVED" and arrived["capacity"]["reviewReason"] is None, "Review did not resolve")
    outcomes["refusal"] = {"review": "REVIEW", "otherReferralUnaffected": True, "resolvedBy": "ARRIVED"}

    call = board_api(smoke, trials["cancel"])
    cancel = action(call, "volunteer-a", "cancel", 0)["outcome"]
    require(cancel["status"] == "CANCELLED" and call("board")["shelters"]["A"]["usablePlaces"] == 4, "Cancellation did not release")
    outcomes["cancel"] = {"status": "CANCELLED", "usable": 4}
    return outcomes


def replacement_flow(smoke):
    now = datetime.now(timezone.utc)
    fixtures = {name: route_board(name, now, status) for name, status in
                (("replacement-open", "ACCEPTED"), ("replacement-review", "IN_TRANSIT"))}
    trials = smoke.seed_boards(fixtures, now)
    results = {}
    for name, trial in trials.items():
        call = board_api(smoke, trial)
        original = call("board")["groups"]["F4"]["createdAt"]
        call("shelters/A/offer", actor="caretaker-a", method="PUT", body={
            "expectedVersion": 0, "offerId": "seeded-A", "offeredTotal": 3, "category": "FAMILY",
        })
        # B already has an unrelated arrival of two. The replacement total must
        # include those two plus the four new places set aside for F4.
        b = call("shelters/B/offer", actor="caretaker-b", method="PUT", body={
            "expectedVersion": 1, "offeredTotal": 6, "category": "FAMILY",
        })
        preview = call("plan")
        if name == "replacement-review":
            view = call("board")
            require(not preview["assignments"] and view["groups"]["F4"]["status"] == "REVIEW"
                    and view["groups"]["F4"]["referral"]["shelterId"] == "A", "New offer moved travelling family")
            results[name] = {"status": "REVIEW", "shelterId": "A", "newPlacesAtB": b["outcome"]["usablePlaces"]}
            continue
        require([entry["shelterId"] for entry in preview["assignments"]] == ["B"], "Replacement proposal did not use B")
        approval = call("plans/approve", body={"expectedVersion": 2, "fingerprint": preview["fingerprint"]})
        assigned, = approval["outcome"]["holds"]
        new_ref = assigned["referralId"]
        require(new_ref != "ref-F4" and action(call, "volunteer-a", "depart", 3, expected=409)["code"]
                == "REFERRAL_CHANGED", "Closed attempt became actionable")
        require(action(call, "volunteer-a", "depart", 3, new_ref, expected=409)["code"]
                == "INVALID_TRANSITION", "Fresh caretaker acceptance was bypassed")
        action(call, "caretaker-b", "accept", 3, new_ref)
        action(call, "volunteer-a", "depart", 4, new_ref)
        arrived = action(call, "caretaker-b", "arrive", 5, new_ref)
        view = call("board")
        require(arrived["outcome"]["status"] == "ARRIVED" and view["groups"]["F4"]["createdAt"] == original
                and view["groups"]["F4"]["referral"]["shelterId"] == "B"
                and view["groups"]["P2"]["referral"]["referralId"] == "ref-P2", "Replacement lost the original wait or changed P2")
        smoke.ledger(trial[0], 6, 6)
        results[name] = {"status": "ARRIVED", "shelterId": "B", "originalWaitPreserved": True,
                         "pinnedArrivalPreserved": True, "freshAcceptanceRequired": True}
    return results


def live_boundaries(smoke):
    now = datetime.now(timezone.utc)
    deadline = now + timedelta(seconds=38)
    axes = [
        (name, actor, status, first)
        for name, actor, status in (("accept", "caretaker-a", "HELD"), ("depart", "volunteer-a", "ACCEPTED"))
        for first in ("HOLD_EXPIRED", "OFFER_EXPIRED")
    ]
    boards = {
        f"{name}-{first}-{when}": route_board(
            f"{name}-{first}-{when}", now, status,
            hold_end=deadline if first == "HOLD_EXPIRED" else deadline + timedelta(minutes=2),
            offer_end=deadline if first == "OFFER_EXPIRED" else deadline + timedelta(minutes=2),
        )
        for name, _, status, first in axes for when in ("before", "after")
    }
    trials = smoke.seed_boards(boards, now)
    outcomes = {}
    server_time = now
    for name, actor, _, first in axes:
        label = f"{name}-{first}-before"
        trial = trials[label]
        call = board_api(smoke, trial)
        reply = action(call, actor, name, 0)
        server_time = datetime.fromisoformat(reply["serverTime"])
        require(server_time < deadline and reply["outcome"]["status"] == ("ACCEPTED" if name == "accept" else "IN_TRANSIT"),
                "Expected success before the applicable deadline")
        outcomes[label] = {"http": 200, "millisecondsFromDeadline": round((server_time - deadline).total_seconds() * 1000)}
    time.sleep(max(0, (deadline - server_time).total_seconds()) + 0.5)
    for name, actor, _, first in axes:
        label = f"{name}-{first}-after"
        trial = trials[label]
        call = board_api(smoke, trial)
        rejection = action(call, actor, name, 0, expected=409)
        require(rejection["code"] == first, "Action did not report the relevant deadline")
        state, events = smoke.ledger(trial[0], 1, 1)
        group = state["groups"]["M"]["F4"]["M"]
        event, = events
        cleanup_time = datetime.fromisoformat(event["occurredAt"]["S"])
        require(group["status"]["S"] == "OPEN" and "referral" not in group
                and event["operation"]["S"] == "RECONCILE_EXPIRY" and cleanup_time >= deadline,
                "Late action applied or released the wrong referral")
        outcomes[label] = {"http": 409, "code": first, "millisecondsFromDeadline":
                           round((cleanup_time - deadline).total_seconds() * 1000)}
    return outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("api", "origin", "table", "log-group", "revision"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--replacement-only", action="store_true")
    args = parser.parse_args()
    smoke = PhaseFiveSmoke(args)
    require(smoke.http("/v1/health", 200)["revision"] == args.revision, "Wrong deployed build")
    if args.replacement_only:
        args.output.write_text(json.dumps({
            "deploymentRevision": args.revision, "checkedAtUtc": datetime.now(timezone.utc).isoformat(),
            "replacement": replacement_flow(smoke),
        }, indent=2) + "\n", encoding="utf-8")
        print("Phase 6 AWS replacement cases passed.")
        return
    now = datetime.now(timezone.utc)
    fixtures = {
        name: route_board(name, now, status, two_families=name in {"two-families", "refusal"})
        for name, status in (
            ("journey", None), ("two-families", "HELD"), ("walk-in-before", "ACCEPTED"),
            ("walk-in-after", "IN_TRANSIT"), ("withdraw-before", "ACCEPTED"),
            ("withdraw-after", "ACCEPTED"), ("refusal", "IN_TRANSIT"), ("cancel", "HELD"),
            ("repeat-decline", "HELD"),
        )
    }
    trials = smoke.seed_boards(fixtures, now)
    data = {
        "environment": "Deployed AWS API", "region": args.region, "deploymentRevision": args.revision,
        "handoff": full_handoff(smoke, trials["journey"]),
        "recovery": recovery_flows(smoke, trials),
        "replacement": replacement_flow(smoke),
        "liveDeadlines": live_boundaries(smoke),
        "checkedAtUtc": datetime.now(timezone.utc).isoformat(),
    }
    args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("Phase 6 AWS smoke passed the full handoff, recovery branches, history, and eight live deadline cases.")


if __name__ == "__main__":
    main()
