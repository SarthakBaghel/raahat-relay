"""Reproducible local allocation study with isolated policy histories."""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from itertools import product
import json
from pathlib import Path
from random import Random

from backend.deadlines import HOLD_DURATION, effective_board, timestamp
from backend.handoff import PROTECTED, prepare_action, prepare_offer
from backend.planner import COMMITTED, METHODS, capacity, exclusion, solve
from scripts.phase4_cases import REFERENCE_TIME, fixture


STATIC = ("spare-capacity", "scarcity", "mixed-sizes", "category-restrictions")
TIMED = ("staggered", "withdrawal", "delayed-confirmation", "long-waits")
VERSION = "allocation-study-v2"
INVARIANTS = ("SPLIT_OR_FIXED_GROUP", "EXPIRED_OR_UNAVAILABLE", "INELIGIBLE", "OVER_ALLOCATION",
              "DISPLACED_PROTECTED_GROUP", "RESET_ORIGINAL_WAIT")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def make_inputs(cohort, seed):
    rng = Random(seed)
    when = REFERENCE_TIME
    example = fixture("last-four", when)
    family, general = example["shelters"]["A"], {**example["shelters"]["C"], "category": "GENERAL"}
    base = {"version": 0, "mode": "TRIAL", "scenarioId": cohort}
    base["shelters"] = {
        "A": {**family, "offeredTotal": rng.randint(4, 7)},
        "B": {**family, "offeredTotal": rng.randint(4, 7), "offerId": "offer-B"},
    }
    group_sizes = [rng.randint(2, 5) for _ in range(4)]
    arrivals = [0] * 4
    events = []
    if cohort == "spare-capacity":
        for site in base["shelters"].values():
            site["offeredTotal"] = 10
    elif cohort == "scarcity":
        base["shelters"]["B"]["offeredTotal"] = 2
    elif cohort == "category-restrictions":
        base["shelters"]["B"] = {**general, "offeredTotal": 6, "offerId": "offer-B"}
        base["shelters"]["C"] = {**general, "offeredTotal": 6, "categoryRestriction": True}
    elif cohort == "staggered":
        arrivals[1:] = [60] * 3
    elif cohort == "withdrawal":
        events = [{"at": 25, "action": "depart-one", "site": "A"},
                  {"at": 60, "action": "withdraw", "site": "A"}]
    elif cohort == "delayed-confirmation":
        base["shelters"]["A"]["validUntil"] = (when + timedelta(seconds=30)).isoformat()
        base["shelters"]["B"] = {"category": "FAMILY", "offerStatus": "NONE"}
        events = [{"at": 40, "action": "observe"},
                  {"at": 80, "action": "confirm", "site": "B", "total": rng.randint(4, 7)}]
    elif cohort == "long-waits":
        group_sizes, arrivals = [4, 2, 2, 2], [0, 60, 60, 60]
        base["shelters"] = {"A": {"category": "FAMILY", "offerStatus": "NONE"}}
        events = [{"at": 60, "action": "confirm", "site": "A", "total": 4}]

    groups = {}
    for index, size in enumerate(group_sizes):
        age = 1200 if cohort == "long-waits" and index == 0 else rng.randrange(1, 100)
        seconds = arrivals[index] or -age
        groups[f"G{index + 1}"] = {
            "size": size, "status": "OPEN", "requirement": (
                "GENERAL" if cohort == "category-restrictions" and index % 2 == 0 else "FAMILY"),
            "createdAt": (when + timedelta(seconds=seconds)).isoformat(),
            "creatorId": "volunteer-a", "declinedOfferIds": [],
            "distanceMetres": {site: rng.choice((None, 100, 250, 500, 850)) for site in base["shelters"]},
        }
    base["groups"] = {group: row for group, row in groups.items() if timestamp(row["createdAt"]) <= when}
    if cohort == "withdrawal":
        base["shelters"]["C"] = example["shelters"]["C"]
        base["groups"]["P2"] = example["groups"]["P2"]
    return base, groups, events


def validate(board, proposal, now):
    groups, sites = board["groups"], board["shelters"]
    room = {site: capacity(board, site, now) for site in sites}
    used, seen = Counter(), set()
    for row in proposal["assignments"]:
        group, site = row["groupId"], row["shelterId"]
        require(group not in seen and groups[group]["status"] == "OPEN"
                and row["size"] == groups[group]["size"], "SPLIT_OR_FIXED_GROUP")
        remaining, status = room[site]
        require(status == "CURRENT" and row["offerId"] == sites[site]["offerId"] and
                row["validUntil"] == sites[site]["validUntil"], "EXPIRED_OR_UNAVAILABLE")
        require(exclusion(groups[group], sites[site], status, remaining["usablePlaces"]) is None, "INELIGIBLE")
        used[site] += row["size"]
        require(used[site] <= remaining["usablePlaces"], "OVER_ALLOCATION")
        seen.add(group)


def oracle(board):
    """Enumerate all maps directly from fixture rules, independent of planner choice construction."""
    groups, sites = board["groups"], board["shelters"]
    order = sorted(groups, key=lambda group: (groups[group]["createdAt"], group))
    best, answer = None, None
    for placements in product([None, *sorted(sites, reverse=True)], repeat=len(order)):
        used, served, distances = Counter(), {}, []
        for group, site in zip(order, placements):
            if site is None:
                continue
            row, shelter = groups[group], sites[site]
            if shelter.get("categoryRestriction") or row["requirement"] != shelter["category"]:
                break
            used[site] += row["size"]
            if used[site] > shelter["offeredTotal"]:
                break
            served[group] = site
            distances.append(row["distanceMetres"].get(site))
        else:
            score = (-sum(used.values()), -len(served), distances.count(None),
                     sum(value for value in distances if value is not None),
                     tuple(not site for site in placements), tuple(site or "" for site in placements))
            if best is None or score < best:
                best, answer = score, served
    return answer


def targets(proposal):
    return {row["groupId"]: row["shelterId"] for row in proposal["assignments"]}


def hold(board, proposal, now, step):
    # The baseline policies are evaluated with the same expiry rule as prepare_approval.
    for row in proposal["assignments"]:
        group = row["groupId"]
        board["groups"][group].update(status="HELD", referral={
            "referralId": f"held-{step}-{group}", "shelterId": row["shelterId"], "offerId": row["offerId"],
            "heldAt": now.isoformat(), "holdUntil": min(now + HOLD_DURATION, timestamp(row["validUntil"])).isoformat(),
        })


def apply_event(board, event, now):
    action, site = event["action"], event.get("site")
    if action == "observe":
        return board
    if action == "depart-one":
        group = next((group for group, row in sorted(board["groups"].items()) if row["status"] == "HELD"
                      and row["referral"]["shelterId"] == site), None)
        if group is None:
            return board
        referral = board["groups"][group]["referral"]["referralId"]
        accepted = prepare_action(board, {"role": "CARETAKER", "allowedShelterId": site}, group,
                                  {"action": "accept", "referralId": referral}, now)[0]
        return prepare_action(accepted, {"role": "VOLUNTEER", "actorId": "volunteer-a"}, group,
                              {"action": "depart", "referralId": referral}, now)[0]
    body = {"action": "withdraw" if action == "withdraw" else "update",
            "offerId": board["shelters"][site].get("offerId"), "reason": "SITE_CLOSED",
            "offeredTotal": event.get("total"), "category": "FAMILY"}
    updated = prepare_offer(board, site, body, now)[0]
    if action == "confirm":
        updated["shelters"][site]["offerId"] = f"offer-{site}-{event['at']}"
    return updated


def timed_policy(base, groups, events, method, end=120):
    board = deepcopy(base)
    future = {group: row for group, row in groups.items() if group not in board["groups"]}
    moments = {0, end, *[event["at"] for event in events],
               *[int((timestamp(row["createdAt"]) - REFERENCE_TIME).total_seconds()) for row in future.values()]}
    steps = []
    for step in sorted(moments):
        now = REFERENCE_TIME + timedelta(seconds=step)
        previous = deepcopy(board["groups"])
        for group, row in future.items():
            if group not in board["groups"] and timestamp(row["createdAt"]) <= now:
                board["groups"][group] = deepcopy(row)
        for event in events:
            if event["at"] == step:
                board = apply_event(board, event, now)
        board, due = effective_board(board, now)
        for group, row in previous.items():
            current = board["groups"][group]
            if row["status"] in PROTECTED:
                require(current["status"] in PROTECTED and all(
                    current["referral"][key] == row["referral"][key] for key in ("referralId", "shelterId")
                ),
                        "DISPLACED_PROTECTED_GROUP")
            require(current["createdAt"] == row["createdAt"], "RESET_ORIGINAL_WAIT")
        details = solve(board, now)[2]
        proposal = details["comparisons"][method]
        validate(board, proposal, now)
        fixed = {group: row["referral"]["shelterId"] for group, row in board["groups"].items()
                 if row["status"] in COMMITTED}
        reviews = sorted(group for group in fixed if board["groups"][group]["status"] == "REVIEW")
        assignments = targets(proposal)
        covered = (fixed.keys() - set(reviews)) | assignments.keys()
        distances = [board["groups"][group]["distanceMetres"].get(assignments.get(group, fixed.get(group)))
                     for group in covered]
        pending = proposal["pendingGroupIds"]
        steps.append({"at": now.isoformat(), "newlyVisible": sorted(board["groups"].keys() - previous.keys()),
                      "reopened": sorted(set(due) | {group for group, row in previous.items()
                          if row["status"] in {"HELD", "ACCEPTED"} and board["groups"][group]["status"] == "OPEN"}),
                      "commitments": fixed, "reviews": reviews, "assignments": proposal["assignments"],
                      "coveredGroupIds": sorted(covered),
                      "coveredPeople": sum(board["groups"][group]["size"] for group in covered),
                      "coveredGroups": len(covered), "pending": pending,
                      "oldestPendingSeconds": max((int((now - timestamp(board["groups"][group]["createdAt"]))
                                                       .total_seconds()) for group in pending), default=0),
                      "distanceMetresKnown": sum(metres for metres in distances if metres is not None),
                      "unknownDistanceCount": distances.count(None),
                      "exactSolverMs": details["solverMs"] if method == "raahat" else None})
        if step < end:
            hold(board, proposal, now, step)
    return steps


def outcome_tally(rows, cohort, baseline):
    outcomes = Counter()
    for row in rows:
        if row["sample"] != cohort or "counts" not in row:
            continue
        delta = row["counts"]["raahat"] - row["counts"][baseline]
        outcomes["wins" if delta > 0 else "losses" if delta < 0 else "ties"] += 1
    return {key: outcomes[key] for key in ("wins", "ties", "losses")}


def distance_comparison(rows, sample, baseline):
    equal = unknown = changed_groups = 0
    differences = []
    for row in rows:
        if row["sample"] != sample or "counts" not in row or row["counts"]["raahat"] != row["counts"][baseline]:
            continue
        equal += 1
        exact, other = (row["methods"][method] for method in ("raahat", baseline))
        if sample == "timed":
            exact, other = exact[-1], other[-1]
            changed_groups += exact["coveredGroupIds"] != other["coveredGroupIds"]
        else:
            changed_groups += targets(exact).keys() != targets(other).keys()
        if exact["unknownDistanceCount"] or other["unknownDistanceCount"]:
            unknown += 1
            continue
        differences.append(exact["distanceMetresKnown"] - other["distanceMetresKnown"])
    return {"equalHeadcountCases": equal, "casesWithDifferentSelectedGroups": changed_groups,
            "excludedWithUnknownDistance": unknown, "fullyKnownCases": len(differences),
            "raahatShorter": sum(value < 0 for value in differences),
            "sameTotalMetres": sum(value == 0 for value in differences),
            "raahatLonger": sum(value > 0 for value in differences)}


def report(seed, static_count, timed_count):
    samples = []
    rng = Random(seed)
    for cohort in STATIC + TIMED:
        static = cohort in STATIC
        for index in range(static_count if static else timed_count):
            sample = {"sample": "static" if static else "timed", "cohort": cohort,
                      "index": index + 1, "seed": rng.getrandbits(48)}
            try:
                base, groups, events = make_inputs(cohort, sample["seed"])
                sample.update(board=base, requests=groups, externalEvents=events)
                if static:
                    details = solve(base, REFERENCE_TIME)[2]
                    proposals = details["comparisons"]
                    for proposal in proposals.values():
                        validate(base, proposal, REFERENCE_TIME)
                    if index < 5:
                        answer = oracle(base)
                        shuffled = {**base, "groups": dict(reversed(base["groups"].items())),
                                    "shelters": dict(reversed(base["shelters"].items()))}
                        require(answer == targets(proposals["raahat"]) ==
                                targets(solve(shuffled, REFERENCE_TIME)[0]), "ORDERED_OBJECTIVE_MISMATCH")
                        sample["exhaustiveMatchedIncludingShuffledInput"] = True
                    sample.update(methods=proposals, exactSolverMs=details["solverMs"],
                                  counts={method: proposal["peopleProposed"] for method, proposal in proposals.items()})
                else:
                    methods = {method: timed_policy(base, groups, events, method) for method in METHODS}
                    if cohort == "delayed-confirmation":
                        require(all(not steps[1]["assignments"] and not steps[1]["commitments"] and
                                    steps[2]["assignments"] for steps in methods.values()), "INCORRECT_EXPIRY_RECOVERY")
                    if cohort == "staggered":
                        changed = deepcopy(groups)
                        for group in changed.keys() - base["groups"].keys():
                            changed[group]["size"] = 1 if changed[group]["size"] != 1 else 2
                        for method, steps in methods.items():
                            earlier = timed_policy(base, changed, events, method)[0]
                            require(targets(earlier) == targets(steps[0]), "FUTURE_INPUT_LEAK")
                        sample["futureIsolationChecked"] = True
                    if cohort == "withdrawal":
                        future = [event for event in events if event["action"] != "withdraw"]
                        for method, steps in methods.items():
                            altered = timed_policy(base, groups, future, method)
                            for step, other in zip(steps[:2], altered[:2]):
                                require(targets(step) == targets(other) and step["commitments"] == other["commitments"],
                                        "FUTURE_CLOSURE_LEAK")
                        sample["futureClosureIsolationChecked"] = True
                    sample.update(methods=methods, counts={method: steps[-1]["coveredPeople"]
                                                           for method, steps in methods.items()})
            except (ValueError, KeyError, TypeError, RuntimeError) as error:
                sample["failure"] = str(error)
            samples.append(sample)
    summary = {cohort: {baseline: outcome_tally(samples, cohort, baseline)
                        for baseline in METHODS if baseline != "raahat"} for cohort in ("static", "timed")}
    return {"fixtureVersion": VERSION, "environment": "Local controlled-clock policy simulation",
            "seed": seed, "referenceTimeUtc": REFERENCE_TIME.isoformat(),
            "checkedAtUtc": datetime.now(timezone.utc).isoformat(),
            "completed": sum("counts" in row for row in samples),
            "failed": sum("failure" in row for row in samples),
            "exhaustiveMatches": sum(row.get("exhaustiveMatchedIncludingShuffledInput", False) for row in samples),
            "invariantFailures": {name: sum(row.get("failure") == name for row in samples) for name in INVARIANTS},
            "headcountWinTieLoss": summary,
            "distanceAtEqualHeadcount": {
                category: {baseline: distance_comparison(samples, category, baseline)
                           for baseline in METHODS if baseline != "raahat"} for category in ("static", "timed")
            },
            "cases": samples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=8164)
    parser.add_argument("--static-per-cohort", type=int, default=15)
    parser.add_argument("--timed-per-cohort", type=int, default=10)
    parser.add_argument("--source-revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.static_per_cohort < 1 or args.timed_per_cohort < 1:
        parser.error("Use positive cohort counts.")
    result = report(args.seed, args.static_per_cohort, args.timed_per_cohort)
    result["sourceRevision"] = args.source_revision
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({key: value for key, value in result.items() if key != "cases"}, indent=2))
    return int(bool(result["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
