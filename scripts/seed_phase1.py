"""Create isolated, expiring Phase 1 fixtures and save invitations privately."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import urlencode


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "phase1.json"


def make_run(phase2=False, *, initial_board=None, now=None):
    now = now or datetime.now(timezone.utc)
    end = now + timedelta(hours=4)
    run_id = f"trial-{secrets.token_hex(6)}"
    board = initial_board if initial_board is not None else json.loads(FIXTURE.read_text(encoding="utf-8"))
    if initial_board is None:
        board["groups"]["F4"]["createdAt"] = now.isoformat()
    if phase2:
        board["scenarioId"] = "phase2-last-four"
        board["shelters"]["A"].update(
            offerId=f"offer-{secrets.token_hex(6)}", offeredTotal=4, offerStatus="ACTIVE",
            confirmedAt=now.isoformat(), validUntil=(now + timedelta(minutes=15)).isoformat(),
        )
    board.update(
        PK=f"RUN#{run_id}", SK="STATE", updatedAt=now.isoformat(),
        expiresAt=end.isoformat(), purgeAt=int((end + timedelta(days=1)).timestamp()),
    )
    records = [board]
    tokens = {}
    for actor, role in (
        ("volunteer-a", "VOLUNTEER"),
        ("coordinator-a", "COORDINATOR"),
        ("coordinator-b", "COORDINATOR"),
    ):
        token = secrets.token_urlsafe(32)
        tokens[actor] = token
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        records.append({
            "PK": f"AUTH#{digest}", "SK": "GRANT", "actorId": actor, "role": role,
            "runId": run_id, "expiresAt": board["expiresAt"], "purgeAt": board["purgeAt"],
            "revoked": False,
        })
    return run_id, records, tokens, end.isoformat()


def dynamodb_value(value):
    if value is None:
        return {"NULL": True}
    if isinstance(value, bool):
        return {"BOOL": value}
    if isinstance(value, int):
        return {"N": str(value)}
    if isinstance(value, str):
        return {"S": value}
    if isinstance(value, list):
        return {"L": [dynamodb_value(item) for item in value]}
    if isinstance(value, dict):
        return {"M": {name: dynamodb_value(item) for name, item in value.items()}}
    raise TypeError(f"Unsupported fixture value type {type(value).__name__}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase2", action="store_true", help="Seed a fresh 15-minute offer for the Phase 2 smoke test.")
    parser.add_argument("--table", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--web-url", required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a fresh path outside the repository for the invitation file.")
    if args.output.resolve().is_relative_to(FIXTURE.parent.parent):
        parser.error("Keep the invitation file outside the repository.")

    run_id, primary, invitations, expires_at = make_run(args.phase2)
    _, secondary, secondary_tokens, _ = make_run()
    records = primary + secondary
    items = [{"PutRequest": {"Item": dynamodb_value(record)["M"]}} for record in records]
    with TemporaryDirectory(prefix="raahat-seed-") as directory:
        payload = Path(directory) / "items.json"
        payload.write_text(json.dumps({"RequestItems": {args.table: items}}), encoding="utf-8")
        response = subprocess.run(
            ["aws", "dynamodb", "batch-write-item", "--profile", args.profile, "--region", args.region,
             "--no-cli-pager", "--cli-input-json", payload.as_uri(), "--output", "json"],
            capture_output=True, text=True, check=False,
        )
    if response.returncode:
        raise SystemExit(response.stderr.strip() or "DynamoDB rejected the fixture.")
    if json.loads(response.stdout).get("UnprocessedItems"):
        raise SystemExit("DynamoDB did not accept all fixture records. Try again with a fresh run.")
    links = {
        actor: f"{args.web_url.rstrip('/')}/#{urlencode({'run': run_id, 'token': token})}"
        for actor, token in invitations.items()
    }
    output = {
        "run": run_id, "expiresAt": expires_at, "links": links,
        "volunteerToken": invitations["volunteer-a"],
        "coordinatorToken": invitations["coordinator-a"],
        "secondCoordinatorToken": invitations["coordinator-b"],
        "foreignToken": secondary_tokens["volunteer-a"],
    }
    with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as destination:
        json.dump(output, destination, indent=2)
        destination.write("\n")
    print(f"Seeded {run_id}. Private invitations saved at {args.output}.")


if __name__ == "__main__":
    main()
