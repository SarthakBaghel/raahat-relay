"""Seed synthetic boards, verify the deployed solver and save redacted evidence."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from scripts.phase4_cases import FIXTURE_VERSION, METHODS, NAMES, fixture, totals
from scripts.seed_phase1 import dynamodb_value, make_run


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


class UnexpectedStatus(RuntimeError):
    def __init__(self, expected, observed, code):
        super().__init__(f"Expected HTTP {expected}, observed {observed} ({code})")
        self.observed = observed


class Smoke:
    def __init__(self, args):
        self.args = args
        self.aliases = {}

    def aws(self, *arguments):
        args = self.args
        process = subprocess.run(
            ["aws", "--profile", args.profile, "--region", args.region, "--no-cli-pager",
             "--output", "json", *arguments],
            check=False, text=True, capture_output=True,
        )
        if process.returncode:
            raise RuntimeError(f"AWS {arguments[0]} {arguments[1]} failed: {process.stderr.strip()}")
        return json.loads(process.stdout)

    def seed(self):
        now = datetime.now(timezone.utc)
        runs, records = {}, []
        for name in NAMES:
            run, items, grants, _ = make_run(initial_board=fixture(name, now), now=now)
            runs[name] = (run, grants)
            records.extend({"PutRequest": {"Item": dynamodb_value(item)["M"]}} for item in items)
        with TemporaryDirectory(prefix="raahat-phase4-seed-") as directory:
            payload = Path(directory) / "items.json"
            payload.write_text(json.dumps({"RequestItems": {self.args.table: records}}))
            result = self.aws("dynamodb", "batch-write-item", "--cli-input-json", payload.as_uri())
        require(not result.get("UnprocessedItems"), "DynamoDB did not seed all the isolated runs")
        return runs

    def http(self, path, expected, *, token=None, body=None, command_key=None, method=None):
        headers = {"Origin": self.args.origin}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if body is not None:
            headers.update({"Content-Type": "application/json", "Idempotency-Key": command_key})
        request = Request(self.args.api.rstrip("/") + path, headers=headers,
                          data=json.dumps(body).encode() if body is not None else None, method=method)
        time.sleep(0.23)
        try:
            response = urlopen(request, timeout=12)
        except HTTPError as failure:
            response = failure
        with response:
            raw = response.read()
            if response.status != expected:
                try:
                    code = json.loads(raw).get("code")
                except (ValueError, AttributeError):
                    code = None
                raise UnexpectedStatus(expected, response.status, code)
            data = json.loads(raw)
            require(response.headers.get("Access-Control-Allow-Origin") == self.args.origin,
                    "Configured origin missing from response")
            return data

    def alias(self, raw_id):
        return self.aliases.setdefault(raw_id, f"request-{len(self.aliases) + 1:02d}")

    def ledger(self, run, expected_version, event_count):
        result = self.aws("dynamodb", "query", "--table-name", self.args.table, "--consistent-read",
                          "--key-condition-expression", "PK = :pk", "--expression-attribute-values",
                          json.dumps({":pk": {"S": f"RUN#{run}"}}))
        state, = [item for item in result["Items"] if item["SK"]["S"] == "STATE"]
        events = [item for item in result["Items"] if item["SK"]["S"].startswith("EVT#")]
        require(int(state["version"]["N"]) == expected_version and len(events) == event_count,
                "Unexpected board version or approval-event count")
        return state, events

    def trace(self, reply, expected_code, replayed=None, operation="approve"):
        raw_id = reply["requestId"]
        for _ in range(16):
            events = self.aws("logs", "filter-log-events", "--log-group-name", self.args.log_group,
                              "--filter-pattern", f'"{raw_id}"')["events"]
            for event in events:
                try:
                    message = json.loads(event["message"].strip().split("\t")[-1])
                except json.JSONDecodeError:
                    continue
                if message.get("requestId") != raw_id:
                    continue
                require(message.get("status") == expected_code and message.get("operation") == operation,
                        "Unexpected approval log")
                summary = {"requestAlias": self.alias(raw_id), "status": expected_code}
                if replayed is not None:
                    require(message.get("replayed") == replayed and
                            message.get("originalRequestId") == reply["originalRequestId"], "Trace mismatch")
                    summary.update(replayed=replayed, originalRequestAlias=self.alias(message["originalRequestId"]))
                return summary
            time.sleep(2)
        raise RuntimeError("Approval trace missing from CloudWatch")


def run_smoke(smoke):
    require(smoke.http("/v1/health", 200)["revision"] == smoke.args.revision, "Unexpected deployment revision")
    runs = smoke.seed()
    observed = {}
    for name, (run, grants) in runs.items():
        base = f"/v1/runs/{run}"
        first, second = (grants[actor] for actor in ("coordinator-a", "coordinator-b"))
        before = smoke.ledger(run, 0, 0)
        plan = smoke.http(base + "/plan", 200, token=first)
        repeat = smoke.http(base + "/plan", 200, token=second)
        require(plan["fingerprint"] == repeat["fingerprint"] and plan["assignments"] == repeat["assignments"],
                f"{name}: shared preview")
        require(smoke.ledger(run, 0, 0) == before, f"{name}: preview mutated state")
        observed[name] = {"peopleProposed": totals(plan["comparisons"]), "previewIsReadOnly": True}
        payload = {"expectedVersion": plan["version"], "fingerprint": plan["fingerprint"]}

        def approve(token, status, key, submitted=None):
            return smoke.http(base + "/plans/approve", status, token=token,
                              body=payload if submitted is None else submitted, command_key=key)

        if name == "nine":
            require(observed[name]["peopleProposed"] == [5, 9, 9], "nine-person totals")
            require(plan["tradeOffs"]["bestFit"]["sameAssignments"], "best fit tie not identified")
        elif name == "fifteen":
            require(observed[name]["peopleProposed"] == [12, 12, 15], "fifteen-person totals")
            exact = plan["comparisons"]["raahat"]
            require(sorted(row["groupId"] for row in exact["assignments"]) == ["H3a", "H3b", "H4", "H5"],
                    "Missing family segments")
            require(approve(first, 400, uuid4().hex, {**payload, "method": "bestFit"})["code"] == "INVALID_APPROVAL",
                    "Baseline approval accepted")
            batch = approve(first, 200, uuid4().hex)
            state, events = smoke.ledger(run, 1, 1)
            stored = state["groups"]["M"]
            holds = batch["outcome"]["holds"]
            require(len(holds) == 4 and sum(row["size"] for row in holds) == 15
                    and all(item["M"]["status"]["S"] == "HELD" for item in stored.values())
                    and len(events[0]["changes"]["L"]) == 4, "Batch was not recorded as a single atomic approval")
            observed[name]["approval"] = {"heldPeople": 15, "heldGroups": 4, "events": 1, "version": 1}
        elif name == "fairness":
            waiting, = plan["pending"]
            require(waiting["groupId"] == "F4" and waiting["olderWaitAlert"] and waiting["waitSeconds"] >= 1200
                    and waiting["verifiedTradeOff"]["objective"] == "WHOLE_GROUP_COUNT", "Fairness explanation")
            observed[name]["waiting"] = waiting
        elif name == "directory-only":
            require(not plan["assignments"] and observed[name]["peopleProposed"] == [0, 0, 0], "Directory created capacity")
            require(approve(first, 409, uuid4().hex)["code"] == "PLAN_CHANGED", "Empty approval accepted")
            require(smoke.ledger(run, 0, 0) == before, "Empty approval changed state")
            observed[name]["emptyApproval"] = 409
        elif name == "last-four":
            require([row["groupId"] for row in plan["assignments"]] == ["F4"], "Incorrect last-place pick")
            require(plan["pending"][0]["groupId"] == "G4", "G4 was not kept waiting")
            require(plan["eligibility"]["G4"]["B"]["reason"] == "OFFER_EXPIRED", "Expired B not labelled")
            initial_groups = before[0]["groups"]["M"]
            winner_key = uuid4().hex
            win = approve(first, 200, winner_key)
            state, events = smoke.ledger(run, 1, 1)
            after = state["groups"]["M"]
            require(after["P2"] == initial_groups["P2"] and after["G4"] == initial_groups["G4"]
                    and after["F4"]["M"]["status"]["S"] == "HELD", "Pinned or pending group changed")
            hold, = win["outcome"]["holds"]
            require(hold["groupId"] == "F4" and hold["size"] == 4 and hold["shelterId"] == "A"
                    and not win["replayed"], "Incorrect winning hold")
            stale = approve(second, 409, uuid4().hex)
            require(stale["code"] == "STALE_VERSION", "Second coordinator should receive stale response")
            replay = approve(first, 200, winner_key)
            require(replay["replayed"] and replay["outcome"] == win["outcome"]
                    and replay["originalRequestId"] == win["requestId"] != replay["requestId"], "Retry mismatch")
            require(smoke.ledger(run, 1, 1) == (state, events), "Retry or conflict advanced the ledger")
            require(events[0]["requestId"]["S"] == win["requestId"], "Winning request missing from receipt")
            view = smoke.http(base + "/board", 200, token=second)
            require(view["shelters"]["A"]["usablePlaces"] == 0 and view["shelters"]["A"]["committedPlaces"] == 4,
                    "A's effective capacity is wrong")
            observed[name].update({
                "heldPeople": 4, "heldGroups": 1, "approvalEvents": 1, "boardVersion": 1, "usableAtA": 0,
                "pending": "G4", "pinnedArrival": "P2", "trace": [
                    smoke.trace(win, 200, replayed=False), smoke.trace(stale, 409), smoke.trace(replay, 200, replayed=True),
                ],
            })
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("api", "origin", "table", "log-group", "revision"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run_smoke(Smoke(args))
    args.output.write_text(json.dumps({
        "checkedAtUtc": datetime.now(timezone.utc).isoformat(), "environment": "deployed AWS API",
        "region": args.region, "deploymentRevision": args.revision, "fixtureVersion": FIXTURE_VERSION,
        "methods": METHODS, "scenarios": result,
    }, indent=2) + "\n")
    print("Phase 4 AWS smoke passed all five synthetic cases.")


if __name__ == "__main__":
    main()
