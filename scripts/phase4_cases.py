"""Versioned synthetic boards used by the planner tests and the AWS smoke test."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from backend.planner import METHODS, solve


FIXTURE_VERSION = "phase4-fixtures-v1"
NAMES = ("nine", "fifteen", "fairness", "last-four", "directory-only")
REFERENCE_TIME = datetime(2026, 12, 17, 14, 30, tzinfo=timezone.utc)


def fixture(name, now):
    def site(site_id, places, category="FAMILY", expires=15):
        return {
            "category": category, "offeredTotal": places, "offerStatus": "ACTIVE",
            "offerId": f"offer-{site_id}", "confirmedAt": (now - timedelta(minutes=15 - expires)).isoformat(),
            "validUntil": (now + timedelta(minutes=expires)).isoformat(),
        }

    def group(size, seconds, distances, requirement="FAMILY"):
        return {
            "size": size, "status": "OPEN", "requirement": requirement,
            "createdAt": (now - timedelta(seconds=seconds)).isoformat(), "distanceMetres": distances,
            "creatorId": "volunteer-a", "declinedOfferIds": [],
        }

    board = {"version": 0, "mode": "TRIAL", "scenarioId": name}
    if name == "nine":
        board["shelters"] = {"A": site("A", 4), "B": site("B", 2), "C": site("C", 3, "GENERAL")}
        board["groups"] = {
            "P2": group(2, 30, {"A": 200, "B": 500}),
            "F4": group(4, 20, {"A": 300, "B": 600}),
            "G3": group(3, 10, {"C": 200}, "GENERAL"),
        }
    elif name == "fifteen":
        board["shelters"] = {"A": site("A", 7), "B": site("B", 8)}
        board["groups"] = {key: group(size, seconds, {"A": 200, "B": 500}) for key, size, seconds in
                           (("H5", 5, 40), ("H4", 4, 30), ("H3a", 3, 20), ("H3b", 3, 10))}
    elif name == "fairness":
        board["shelters"] = {"A": site("A", 4)}
        board["groups"] = {key: group(size, seconds, {"A": 200}) for key, size, seconds in
                           (("F4", 4, 1200), ("P2a", 2, 20), ("P2b", 2, 10))}
    elif name == "last-four":
        board["shelters"] = {"A": site("A", 4), "B": site("B", 6, expires=-1), "C": site("C", 2)}
        board["groups"] = {
            "F4": group(4, 150, {"A": 200, "B": 500, "C": 800}),
            "G4": group(4, 90, {"A": 200, "B": 500, "C": 800}),
            "P2": {**group(2, 500, {"C": 100}), "status": "ARRIVED",
                   "referral": {"referralId": "pinned-p2", "shelterId": "C", "offerId": "offer-C"}},
        }
    elif name == "directory-only":
        path = Path(__file__).resolve().parents[1] / "fixtures" / "directory_only.json"
        board = json.loads(path.read_text(encoding="utf-8"))
        for row in board["groups"].values():
            row["createdAt"] = now.isoformat()
    else:
        raise ValueError(f"Unknown fixture: {name}")
    return board


def totals(results):
    return [results[method]["peopleProposed"] for method in METHODS]


def staggered(board, now):
    first = min(board["groups"], key=lambda group: (board["groups"][group]["createdAt"], group))
    initial = {**board, "groups": {first: board["groups"][first]}}
    phase_one = solve(initial, now)[2]["comparisons"]
    coverage = {}
    for method in METHODS:
        follow_up = deepcopy(board)
        hold, = phase_one[method]["assignments"]
        follow_up["groups"][first].update(status="HELD", referral={
            "shelterId": hold["shelterId"], "holdUntil": (now + timedelta(minutes=5)).isoformat(),
        })
        phase_two = solve(follow_up, now + timedelta(minutes=1))[2]["comparisons"][method]
        coverage[method] = {
            "peopleCovered": hold["size"] + phase_two["peopleProposed"],
            "fixedGroup": first, "fixedShelter": hold["shelterId"],
            "secondWave": phase_two["assignments"], "pendingGroupIds": phase_two["pendingGroupIds"],
        }
    return coverage


def report():
    result = {"fixtureVersion": FIXTURE_VERSION, "methods": METHODS, "environment": "local controlled clock",
              "checkedAt": REFERENCE_TIME.isoformat(), "cases": {}}
    expected = {"nine": ([5, 9, 9], [5, 9, 5]), "fifteen": ([12, 12, 15], [12, 12, 12])}
    for name, (expected_static, expected_staggered) in expected.items():
        board = fixture(name, REFERENCE_TIME)
        comparisons = solve(board, REFERENCE_TIME)[2]["comparisons"]
        waves = staggered(board, REFERENCE_TIME)
        actual_staggered = [waves[method]["peopleCovered"] for method in METHODS]
        if totals(comparisons) != expected_static or actual_staggered != expected_staggered:
            raise RuntimeError(f"Comparison totals changed for {name}")
        result["cases"][name] = {"inputs": board, "batch": comparisons, "twoWaves": waves}
    return result


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
