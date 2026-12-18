"""Seed and rehearse the Phase 12 scenario without participant measurements."""
import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlencode

from scripts.phase5_aws_smoke import PhaseFiveSmoke
from scripts.phase9_aws_smoke import board_fixture


FIXTURE = "phase12-accepted-then-withdrawn-v1"
CUE_DELAY_SECONDS = 30
FIELDS = ("id", "kind", "status", "category", "places", "committed", "destination", "request_time")


def scenario(now):
    board = board_fixture(FIXTURE, now, "OPEN")
    for site, row in board["shelters"].items():
        row["landmarkId"] = f"practice-marker-{site.lower()}"
    return board


def seed_aws(args):
    now = datetime.now(timezone.utc)
    trial, grants = PhaseFiveSmoke(args).seed_boards({"phase12": scenario(now)}, now)["phase12"]
    links = {name: f"{args.origin.rstrip('/')}/#{urlencode({'run': trial, 'token': token})}"
             for name, token in grants.items()}
    with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
        json.dump({"origin": args.origin, "fixtureVersion": FIXTURE, "backupCueDelaySeconds": CUE_DELAY_SECONDS,
                   "trials": {"phase12": links}}, out)
    print("Prepared one staged Relay trial with four isolated roles.")


def read_sheet(path):
    with path.open(newline="") as stream:
        return {row["id"]: row for row in csv.DictReader(stream)}


def write_sheet(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows.values())


def fixture_rows(board):
    rows = {}
    for site, row in board["shelters"].items():
        rows[site] = {"id": site, "kind": "offer", "category": row["category"], "places": row["offeredTotal"],
                      "status": "EXPIRED" if site == "B" else "CONFIRMED", "committed": 2 if site == "C" else 0}
    for group, row in board["groups"].items():
        rows[group] = {"id": group, "kind": "case", "status": row["status"], "places": row["size"],
                       "category": row["requirement"], "destination": (row.get("referral") or {}).get("shelterId", ""),
                       "request_time": row["createdAt"]}
    return rows


def run_manual(args):
    """Follow explicit operator steps through a local shared-file stand-in."""
    now = datetime.now(timezone.utc)
    sheet = args.output.parent / "shared-sheet.csv"
    directory = args.output.parent / "dated-directory.csv"
    with directory.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("record", "observation_date", "shift", "listed", "revised", "occupancy", "current_availability"))
        writer.writerow(("synthetic-directory-example", "2026-12-16", "NIGHT", 50, 20, 26, "UNKNOWN"))

    write_sheet(sheet, fixture_rows(scenario(now)))
    original = read_sheet(sheet)
    events = []

    def edit(actor, event, changes):
        rows = read_sheet(sheet)
        for key, values in changes.items():
            rows[key].update(values)
        write_sheet(sheet, rows)
        events.append({"actor": actor, "event": event})

    started = monotonic()
    assert original["F4"]["status"] == "OPEN" and original["F4"]["destination"] == ""
    assert original["A"]["category"] == original["F4"]["category"] and original["A"]["places"] == "4"
    edit("coordinator", "RESERVE_A", {"F4": {"status": "HELD", "destination": "A"}, "A": {"committed": "4"}})
    assert read_sheet(sheet)["F4"]["status"] == "HELD"
    edit("caretaker-a", "ACCEPT_A", {"F4": {"status": "ACCEPTED"}})

    # As in the matched Relay trial, the facilitator closes A immediately after acceptance.
    edit("facilitator", "WITHDRAW_A", {
        "A": {"status": "WITHDRAWN", "committed": "0"}, "F4": {"status": "OPEN", "destination": ""},
    })
    withdrawn = monotonic()
    waiting = read_sheet(sheet)
    assert waiting["F4"]["status"] == "OPEN" and not waiting["F4"]["destination"]
    assert waiting["B"]["status"] == "EXPIRED" and waiting["C"]["places"] == waiting["C"]["committed"]
    events.append({"actor": "volunteer", "event": "WAIT_WITH_NO_DESTINATION"})
    sleep(max(0, withdrawn + CUE_DELAY_SECONDS - monotonic()))
    cue = monotonic()
    assert cue - withdrawn >= CUE_DELAY_SECONDS
    edit("caretaker-b", "OFFER_B", {"B": {"status": "CONFIRMED", "places": "4"}})

    backup = read_sheet(sheet)
    assert backup["B"]["places"] == backup["F4"]["places"]
    assert backup["B"]["category"] == backup["F4"]["category"]
    assert backup["B"]["status"] == "CONFIRMED" and backup["F4"]["status"] == "OPEN"
    edit("coordinator", "RESERVE_B", {"F4": {"status": "HELD", "destination": "B"}, "B": {"committed": "4"}})
    held = read_sheet(sheet)
    assert held["F4"]["status"] == "HELD" and held["F4"]["destination"] == "B"
    edit("caretaker-b", "ACCEPT_B", {"F4": {"status": "ACCEPTED"}})
    assert read_sheet(sheet)["F4"]["status"] == "ACCEPTED"
    edit("volunteer", "DEPART_B", {"F4": {"status": "IN_TRANSIT"}})
    assert read_sheet(sheet)["F4"]["status"] == "IN_TRANSIT"
    edit("caretaker-b", "ARRIVE_B", {"F4": {"status": "ARRIVED"}})

    final = read_sheet(sheet)
    assert final["F4"]["request_time"] == original["F4"]["request_time"]
    assert final["P2"] == original["P2"] and final["A"]["committed"] == "0"
    assert final["F4"]["status"] == "ARRIVED" and final["F4"]["destination"] == "B"
    assert final["B"]["committed"] == "4"
    assert sum(row["event"] == "ARRIVE_B" for row in events) == 1
    assert monotonic() - started < 8 * 60
    result = {
        "environment": "Scripted local dated-directory CSV and shared-file CSV stand-in",
        "fixtureVersion": FIXTURE, "participantCount": 0, "passed": True,
        "checks": {"withdrawnBeforeDeparture": True, "waitedDuringNoPlacement": True,
                   "backupCueMetThirtySeconds": True, "freshReservationAndAcceptance": True,
                   "originalRequestTimePreserved": True, "unrelatedArrivalPreserved": True,
                   "peopleAtB": 4, "newArrivals": 1, "completedWithinScriptedRoundLimit": True},
        "events": events, "checkedAtUtc": datetime.now(timezone.utc).isoformat(),
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print("Scripted local shared-file workflow passed. The 30-second cue was respected.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("manual", "seed"))
    parser.add_argument("--table")
    parser.add_argument("--origin")
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve().is_relative_to(Path.cwd()):
        parser.error("Choose a new output file in a private directory outside the checkout.")
    if args.mode == "manual":
        run_manual(args)
    else:
        if not args.table or not args.origin:
            parser.error("The seed mode needs the existing DynamoDB table and host origin.")
        seed_aws(args)


if __name__ == "__main__":
    main()
