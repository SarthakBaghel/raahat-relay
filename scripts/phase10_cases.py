"""Prepare private staged trials and the controlled-clock Phase 10 comparisons."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from urllib.parse import urlencode

from backend.planner import METHODS, solve
from scripts.phase4_cases import REFERENCE_TIME, fixture, report
from scripts.phase5_aws_smoke import PhaseFiveSmoke
from scripts.phase9_aws_smoke import board_fixture


VERSION = "phase10-winter-night-v1"


def boards_for(now):
    boards = {name: fixture("last-four", now)
              for name in ("last-four", "repeat", "alternate", "lost-reply", "stale-batch", "untouched")}
    boards["families"] = fixture("fifteen", now)
    boards["waves"] = fixture("fifteen", now)
    boards["waves"]["groups"] = {"H5": boards["waves"]["groups"]["H5"]}
    boards["nine"] = fixture("nine", now)
    boards["fairness"] = fixture("fairness", now)
    boards["walk-in"] = board_fixture("walk-in", now, "IN_TRANSIT")
    for name, board in boards.items():
        board["scenarioId"] = name
        board["landmarkPoints"] = {
            "market-square": {"latitude": "28.61", "longitude": "77.21"},
            "marker-a": {"latitude": "28.61179864", "longitude": "77.21"},
            "marker-b": {"latitude": "28.61449661", "longitude": "77.21"},
            "marker-c": {"latitude": "28.61719457", "longitude": "77.21"},
        }
        for site, row in board["shelters"].items():
            row["landmarkId"] = f"marker-{site.lower()}"
        for group in board["groups"].values():
            group["landmarkId"] = "market-square"
        if name == "walk-in":
            continue
        inactive = ("A", "B") if name in {"stale-batch", "families", "waves", "nine"} else ("A",)
        for site in inactive:
            current = board["shelters"][site]
            board["shelters"][site] = {"landmarkId": current["landmarkId"], "category": current["category"],
                                       "offerStatus": "NONE"}
    return boards


def local_comparison():
    observed = report()
    for name, entry in observed["cases"].items():
        original = entry["inputs"]
        # Recreate the same board in reverse insertion order and check all
        # decisions and pending reasons at the same controlled time.
        reordered = {**original, "groups": dict(reversed(original["groups"].items())),
                     "shelters": dict(reversed(original["shelters"].items()))}
        comparison = solve(reordered, REFERENCE_TIME)[2]
        assert comparison["comparisons"] == entry["batch"], name
        assert comparison["pending"] == solve(original, REFERENCE_TIME)[2]["pending"], name
        initial_id = min(original["groups"], key=lambda key: (original["groups"][key]["createdAt"], key))

        def first_decision(full):
            initial = {**full, "groups": {initial_id: full["groups"][initial_id]}}
            return solve(initial, REFERENCE_TIME)[2]["comparisons"]

        changed = deepcopy(original)
        future_id = next(group for group in changed["groups"] if group != initial_id)
        changed["groups"][future_id]["size"] += 1
        first = first_decision(original)
        assert first == first_decision(changed), name
        entry["checks"] = {"reorderedInputStable": True, "unrevealedGroupChanged": future_id,
                           "firstDecisionUnchanged": True, "policyOrder": METHODS}
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table")
    parser.add_argument("--origin")
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--only", nargs="+")
    args = parser.parse_args()
    if args.local:
        args.output.write_text(json.dumps(local_comparison(), indent=2) + "\n")
        print("Static comparisons, independent two-wave histories and future-input checks passed.")
        return
    if not args.table or not args.origin:
        parser.error("Choose --local or supply the existing table and host origin.")
    if args.output.exists() or args.output.resolve().is_relative_to(Path.cwd()):
        parser.error("Use a new invitation file outside the checkout.")
    now = datetime.now(timezone.utc)
    boards = boards_for(now)
    if args.only:
        if set(args.only) - boards.keys():
            parser.error("Unknown staged trial.")
        boards = {name: boards[name] for name in args.only}
    invites = {
        name: {actor: f"{args.origin.rstrip('/')}/#{urlencode({'run': run, 'token': token})}"
               for actor, token in actors.items()}
        for name, (run, actors) in PhaseFiveSmoke(args).seed_boards(boards, now).items()
    }
    with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump({"origin": args.origin, "fixtureVersion": VERSION, "trials": invites}, stream)
    print(f"Prepared {len(boards)} separate private staged trials.")


if __name__ == "__main__":
    main()
