"""Create disposable Phase 7 browser trials without exposing invitation tokens."""
import argparse
from datetime import datetime, timedelta, timezone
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
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve().is_relative_to(Path.cwd()):
        parser.error("Keep the new invitation file outside the project checkout.")
    now = datetime.now(timezone.utc)
    boards = {name: fixture(name, now) for name in ("nine", "fifteen", "fairness", "last-four", "directory-only")}
    boards.update({
        "journey": route_board("phase7-journey", now),
        "two-families": route_board("phase7-two-families", now, "HELD", two_families=True),
        "travelling": route_board("phase7-review", now, "IN_TRANSIT"),
        "expiring": route_board("phase7-expiring", now, "HELD", offer_end=now + timedelta(seconds=105)),
    })
    boards["expiring"]["groups"]["F4"]["status"] = "OPEN"
    boards["expiring"]["groups"]["F4"].pop("referral")
    for board in boards.values():
        for site_id, site in board["shelters"].items():
            site.setdefault("landmarkId", f"practice-marker-{site_id.lower()}")
    trials = PhaseFiveSmoke(args).seed_boards(boards, now)
    payload = {"origin": args.origin, "trials": {}}
    for name, (run_id, grants) in trials.items():
        payload["trials"][name] = {
            actor: f"{args.origin.rstrip('/')}/#{urlencode({'run': run_id, 'token': token})}"
            for actor, token in grants.items()
        }
    with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump(payload, stream)
    print(f"Seeded {len(trials)} isolated Phase 7 browser trials. Invitations are stored locally.")


if __name__ == "__main__":
    main()
