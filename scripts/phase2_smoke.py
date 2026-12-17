"""Verify an ordered Phase 2 approval on AWS and save redacted evidence."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("api", "origin", "table", "revision", "log-group"):
        parser.add_argument("--" + name, required=True)
    for name in ("invites", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    args = parser.parse_args()
    invites = json.loads(args.invites.read_text())
    run_id = invites["run"]
    run_path = f"/v1/runs/{run_id}"
    first, second = (invites[key] for key in ("coordinatorToken", "secondCoordinatorToken"))
    winner_key, loser_key = uuid4().hex, uuid4().hex
    observations = {}
    aliases = {}

    def redact_id(value):
        return aliases.setdefault(value, f"request-{len(aliases) + 1:02d}")

    def http(label, path, expected, *, token=None, key=None, body=None, method="GET", extra=None):
        headers = {"Origin": args.origin, **(extra or {})}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if key:
            headers["Idempotency-Key"] = key
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = Request(
            args.api.rstrip("/") + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers, method=method,
        )
        time.sleep(0.22)
        try:
            response = urlopen(request, timeout=12)
        except HTTPError as failure:
            response = failure
        with response:
            raw = response.read()
            data = json.loads(raw) if raw else {}
            request_id = response.headers.get("X-Request-Id")
            observations[label] = {"status": response.code}
            if request_id:
                observations[label]["requestAlias"] = redact_id(request_id)
            if "code" in data:
                observations[label]["code"] = data["code"]
            statuses = expected if isinstance(expected, tuple) else (expected,)
            require(response.code in statuses, f"{label}: expected {expected}, got {response.code}, {data.get('code')}")
            return data, response.headers

    def aws(*parameters):
        completed = subprocess.run(
            ["aws", "--profile", args.profile, "--region", args.region, "--no-cli-pager",
             "--output", "json", *parameters], check=False, text=True, capture_output=True,
        )
        if completed.returncode:
            first_line = completed.stderr.strip().splitlines()
            raise RuntimeError(f"AWS {parameters[0]} {parameters[1]} failed. " +
                               (first_line[0] if first_line else "No diagnostic returned."))
        return json.loads(completed.stdout)

    def ledger(label, version, count):
        response = aws(
            "dynamodb", "query", "--table-name", args.table, "--consistent-read",
            "--key-condition-expression", "PK = :pk",
            "--expression-attribute-values", json.dumps({":pk": {"S": f"RUN#{run_id}"}}),
        )
        state, = [record for record in response["Items"] if record["SK"]["S"] == "STATE"]
        events = [record for record in response["Items"] if record["SK"]["S"].startswith("EVT#")]
        family = state["groups"]["M"]["F4"]["M"]
        require(int(state["version"]["N"]) == version and len(events) == count, f"{label} ledger count/version")
        require(family["status"]["S"] == ("HELD" if count else "OPEN"), f"{label} family state")
        require(sum("referral" in group["M"] for group in state["groups"]["M"].values()) == count,
                f"{label} referral count")
        observations[label] = {"version": version, "heldGroups": count, "approvalEvents": len(events)}
        return state, events[0] if count else None

    health, _ = http("health", "/v1/health", 200)
    require(health["revision"] == args.revision, "deployed revision differs")
    preflight = {"Access-Control-Request-Method": "POST",
                 "Access-Control-Request-Headers": "Authorization,Content-Type,Idempotency-Key"}
    _, cors = http("postPreflight", run_path + "/plans/approve", 204, method="OPTIONS", extra=preflight)
    allowed_headers = {part.strip().lower() for part in cors["Access-Control-Allow-Headers"].split(",")}
    require(cors["Access-Control-Allow-Origin"] == args.origin and "POST" in cors["Access-Control-Allow-Methods"]
            and {"authorization", "content-type", "idempotency-key"} <= allowed_headers, "POST CORS headers")
    observations["postPreflight"]["approvedOriginAllowed"] = True
    _, bad_origin = http("otherOriginPreflight", run_path + "/plans/approve", (204, 403, 404), method="OPTIONS",
                         extra={**preflight, "Origin": "https://not-approved.invalid"})
    require(not bad_origin.get("Access-Control-Allow-Origin"), "unapproved origin permitted")
    observations["otherOriginPreflight"]["unapprovedOriginAllowed"] = False
    http("missingGrant", run_path + "/plan", 401)
    http("foreignGrant", run_path + "/plan", 403, token=invites["foreignToken"])
    http("wrongRole", run_path + "/plan", 403, token=invites["volunteerToken"])
    http("unauthenticatedApproval", run_path + "/plans/approve", 401, method="POST", key=winner_key, body={})
    http("foreignApproval", run_path + "/plans/approve", 403, token=invites["foreignToken"],
         method="POST", key=winner_key, body={})
    http("volunteerApproval", run_path + "/plans/approve", 403, token=invites["volunteerToken"],
         method="POST", key=winner_key, body={})

    board, _ = http("boardBefore", run_path + "/board", 200, token=first)
    capacity = {"before": board["shelters"]["A"]}
    require(capacity["before"]["usablePlaces"] == 4 and capacity["before"]["committedPlaces"] == 0, "initial capacity")
    plan_a, _ = http("firstPreview", run_path + "/plan", 200, token=first)
    plan_b, _ = http("secondPreview", run_path + "/plan", 200, token=second)
    require(plan_a["version"] == plan_b["version"] == board["version"] == 0, "preview version")
    require(plan_a["fingerprint"] == plan_b["fingerprint"] and plan_a["assignments"] == plan_b["assignments"],
            "previews differ")
    assignment, = plan_a["assignments"]
    require((assignment["groupId"], assignment["shelterId"], assignment["size"]) == ("F4", "A", 4),
            "unexpected assignment")
    initial, _ = ledger("initialLedger", 0, 0)
    version = plan_a["version"]
    command = {"expectedVersion": version, "fingerprint": plan_a["fingerprint"]}

    def approve(label, expected, token, key, payload):
        return http(label, run_path + "/plans/approve", expected, token=token, key=key, body=payload, method="POST")[0]

    require(approve("forgedPreview", 409, first, uuid4().hex, {**command, "fingerprint": "0" * 64})["code"]
            == "PLAN_CHANGED", "forged preview accepted")
    success = approve("approval", 200, first, winner_key, command)
    require(success["resultingVersion"] == version + 1 and not success["replayed"], "new approval")
    hold, = success["outcome"]["holds"]
    last_offer = initial["shelters"]["M"]["A"]["M"]
    instant = datetime.fromisoformat
    require(instant(last_offer["validUntil"]["S"]) - instant(last_offer["confirmedAt"]["S"]) == timedelta(minutes=15),
            "offer duration")
    require(instant(hold["holdUntil"]) == min(
        instant(hold["heldAt"]) + timedelta(minutes=5), instant(last_offer["validUntil"]["S"]),
    ), "hold deadline")
    after_win = ledger("committedLedger", version + 1, 1)
    require(approve("staleApproval", 409, second, loser_key, command)["code"] == "STALE_VERSION", "stale result")
    require(ledger("staleLedger", version + 1, 1) == after_win, "stale approval changed state")
    replay = approve("sameKeyReplay", 200, first, winner_key, command)
    require(replay["replayed"] and replay["outcome"] == success["outcome"] and
            replay["originalRequestId"] == success["requestId"] != replay["requestId"], "receipt replay")
    require(ledger("replayedLedger", version + 1, 1) == after_win, "exact replay changed state")
    require(approve("changedBody", 409, first, winner_key, {**command, "expectedVersion": version + 1})["code"]
            == "KEY_REUSED", "altered body accepted")
    require(approve("foreignReceipt", 403, second, winner_key, command)["code"] == "RECEIPT_FORBIDDEN",
            "another coordinator retrieved the receipt")
    require(ledger("finalLedger", version + 1, 1) == after_win, "later requests changed state")
    record = after_win[1]
    require(record["requestId"]["S"] == success["requestId"] and record["resultingVersion"]["N"] == "1"
            and record["operation"]["S"] == "APPROVE_PLAN", "durable request correlation")
    board, _ = http("boardAfter", run_path + "/board", 200, token=second)
    capacity["after"] = board["shelters"]["A"]
    require(capacity["after"]["committedPlaces"] == 4 and capacity["after"]["usablePlaces"] == 0
            and board["groups"]["F4"]["status"] == "HELD", "final capacity")
    volunteer, _ = http("volunteerBoardAfter", run_path + "/board", 200, token=invites["volunteerToken"])
    require(list(volunteer["groups"]) == ["F4"] and not volunteer["shelters"]
            and "referral" not in volunteer["groups"]["F4"], "volunteer scope after approval")

    trace = {}
    for label, identifier in (("approval", success["requestId"]), ("retry", replay["requestId"])):
        for _ in range(20):
            response = aws("logs", "filter-log-events", "--log-group-name", args.log_group,
                           "--filter-pattern", f'"{identifier}"')
            messages = []
            for event in response["events"]:
                message = event["message"].strip().split("\t")[-1]
                try:
                    messages.append(json.loads(message))
                except json.JSONDecodeError:
                    continue
            match = next((item for item in messages if item.get("requestId") == identifier), None)
            if match:
                break
            time.sleep(2)
        require(match is not None and match["operation"] == "approve" and match["resultingVersion"] == 1,
                f"{label} CloudWatch correlation")
        trace[label] = {
            "requestAlias": redact_id(identifier), "originalRequestAlias": redact_id(match["originalRequestId"]),
            "status": match["status"], "resultingVersion": match["resultingVersion"], "replayed": match["replayed"],
        }
    trace["dynamoReceipt"] = {"originalRequestAlias": redact_id(record["requestId"]["S"]), "resultingVersion": 1}
    result = {
        "test": "ordered approval and retry", "passed": True, "region": args.region,
        "deploymentRevision": args.revision, "runAlias": "phase2-last-four", "fixtureVersion": "phase2-last-four-v1",
        "checkedAtUtc": datetime.now(timezone.utc).isoformat(),
        "observations": observations,
        "capacity": {name: {key: values[key] for key in ("offeredTotal", "committedPlaces", "usablePlaces")}
                     for name, values in capacity.items()},
        "offerDurationSeconds": 900,
        "holdDurationSeconds": int((instant(hold["holdUntil"]) - instant(hold["heldAt"])).total_seconds()),
        "trace": trace,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    args.output.with_name("trace-ids.local.json").write_text(json.dumps({
        "original": success["requestId"], "replay": replay["requestId"],
    }) + "\n", encoding="utf-8")
    print("Phase 2 AWS smoke passed. Four places held once, stale approval rejected, retry recovered its receipt.")
    print(f"Redacted evidence saved to {args.output}.")


if __name__ == "__main__":
    main()
