"""Prepare Phase 8 browser rehearsals or one unused run for physical phones."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from urllib.parse import urlencode

from scripts.phase4_cases import fixture
from scripts.phase5_aws_smoke import PhaseFiveSmoke
from scripts.phase6_aws_smoke import route_board


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--physical", action="store_true", help="Make one untouched trial for physical devices.")
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve().is_relative_to(Path.cwd()):
        parser.error("Use a new invitation file outside the project checkout.")
    now = datetime.now(timezone.utc)
    names = ("phones",) if args.physical else ("handoff", "reset-one", "reset-two")
    boards = {name: route_board(name, now) for name in names}
    if not args.physical:
        boards["refusal"] = fixture("last-four", now)
    for board in boards.values():
        for site_id, site in board["shelters"].items():
            site.setdefault("landmarkId", f"practice-marker-{site_id.lower()}")
    payload = {"origin": args.origin, "trials": {}}
    for name, (run_id, grants) in PhaseFiveSmoke(args).seed_boards(boards, now).items():
        payload["trials"][name] = {
            actor: f"{args.origin.rstrip('/')}/#{urlencode({'run': run_id, 'token': token})}"
            for actor, token in grants.items()
        }
    with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump(payload, stream, indent=2)
    print(f"Prepared {len(boards)} isolated run(s). The short-lived links are in the private local file.")


if __name__ == "__main__":
    main()
