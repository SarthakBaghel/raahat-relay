"""Seed isolated private trials for the hosted Phase 9 browser checks."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.parse import urlencode

from scripts.phase5_aws_smoke import PhaseFiveSmoke
from scripts.phase9_aws_smoke import board_fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve().is_relative_to(Path.cwd()):
        parser.error("Use a new private invitation file outside the project checkout.")
    now = datetime.now(timezone.utc)
    boards = {
        "expiry": board_fixture("expiry", now, "HELD", hold_end=now + timedelta(seconds=18), two_families=True),
        "conflict": board_fixture("conflict", now, "ACCEPTED"),
        "reduction-conflict": board_fixture("reduction-conflict", now, "ACCEPTED"),
        "refusal": board_fixture("refusal", now, "ACCEPTED"),
        "walk-in": board_fixture("walk-in", now, "IN_TRANSIT"),
        "lost-acceptance": board_fixture("lost-acceptance", now, "HELD"),
    }
    for board in boards.values():
        for name, site in board["shelters"].items():
            site.setdefault("landmarkId", f"practice-marker-{name.lower()}")
    invites = {
        name: {actor: f"{args.origin.rstrip('/')}/#{urlencode({'run': run, 'token': grant})}"
               for actor, grant in actors.items()}
        for name, (run, actors) in PhaseFiveSmoke(args).seed_boards(boards, now).items()
    }
    with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump({"origin": args.origin, "trials": invites}, stream, indent=2)
    print(f"Prepared {len(boards)} private Phase 9 browser trials.")


if __name__ == "__main__":
    main()
