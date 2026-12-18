"""Synchronized distinct-key and identical-key approvals against disposable AWS trials."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
from threading import Barrier, BrokenBarrierError
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from scripts.phase4_aws_smoke import UnexpectedStatus
from scripts.phase4_cases import FIXTURE_VERSION, fixture
from scripts.phase5_aws_smoke import PhaseFiveSmoke


class CheckFailed(Exception):
    """A redaction-safe assertion failed."""


def check(condition, label):
    if not condition:
        raise CheckFailed(label)


def send(api, origin, path, token, key, payload, gate, method="POST"):
    request = Request(api.rstrip("/") + path, method=method, data=payload, headers={
        "Origin": origin, "Authorization": "Bearer " + token,
        "Content-Type": "application/json", "Idempotency-Key": key,
    })
    observed = {}
    try:
        gate.wait(timeout=5)
        t0 = time.monotonic()
        observed["sentAtUtc"] = datetime.now(timezone.utc).isoformat()
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            observed["http"] = response.status
            observed["requestId"] = response.headers.get("X-Request-Id")
            try:
                body = json.loads(response.read())
            except (ValueError, UnicodeError):
                body = {}
        observed["receivedAtUtc"] = datetime.now(timezone.utc).isoformat()
        observed["durationMs"] = round((time.monotonic() - t0) * 1000, 2)
        return observed, body
    except BrokenBarrierError:
        observed["failure"] = "BARRIER_FAILED"
    except TimeoutError:
        observed["failure"] = "TIMEOUT"
    except URLError as error:
        observed["failure"] = "TIMEOUT" if isinstance(error.reason, TimeoutError) else "NETWORK_ERROR"
    except OSError:
        observed["failure"] = "NETWORK_ERROR"
    return observed, {}


def synchronized_pair(smoke, path, credentials, keys, command_body):
    payload = json.dumps(command_body, separators=(",", ":")).encode()
    gate = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(send, smoke.args.api, smoke.args.origin, path, token, key, payload, gate)
            for token, key in zip(credentials, keys)
        ]
        collected = [job.result() for job in futures]
    attempts = []
    for observed, body in collected:
        raw_id = observed.pop("requestId", None)
        attempts.append({
            **observed,
            "requestAlias": smoke.alias(raw_id) if raw_id else None,
            "originalRequestAlias": smoke.alias(body["originalRequestId"]) if body.get("originalRequestId") else None,
            "replayed": body.get("replayed"),
            "code": body.get("code"),
        })
    return attempts, [body for _, body in collected]


def ledger(smoke, run):
    response = smoke.aws(
        "dynamodb", "query", "--table-name", smoke.args.table, "--consistent-read",
        "--key-condition-expression", "PK = :pk",
        "--expression-attribute-values", json.dumps({":pk": {"S": f"RUN#{run}"}}),
    )
    state, = [row for row in response["Items"] if row["SK"]["S"] == "STATE"]
    events = [row for row in response["Items"] if row["SK"]["S"].startswith("EVT#")]
    return state, events


def run_pair(smoke, mode, result, with_trace=False):
    result["stage"] = "setup"
    now = datetime.now(timezone.utc)
    trial = smoke.seed_boards({"phase8-race": fixture("last-four", now)}, now)["phase8-race"]
    run, grants = trial
    prefix = f"/v1/runs/{run}"
    first, second = grants["coordinator-a"], grants["coordinator-b"]
    initial, old_events = ledger(smoke, run)
    original = initial["groups"]["M"]
    snapshot = smoke.http(prefix + "/plan", 200, token=first)
    same = smoke.http(prefix + "/plan", 200, token=second)
    check(snapshot["fingerprint"] == same["fingerprint"] and snapshot["version"] == same["version"] == 0,
          "PREVIEWS_MISMATCH")
    if not snapshot["validUntil"] or datetime.fromisoformat(snapshot["validUntil"]) <= datetime.now(timezone.utc):
        raise CheckFailed("SETUP_EXPIRED")
    check([row["groupId"] for row in snapshot["assignments"]] == ["F4"] and not old_events,
          "FIXTURE_MISMATCH")
    result["samePreview"] = True
    payload = {"expectedVersion": snapshot["version"], "fingerprint": snapshot["fingerprint"]}
    path = prefix + "/plans/approve"
    key = uuid4().hex
    credentials = (first, second) if mode == "distinct" else (first, first)
    keys = (key, uuid4().hex) if mode == "distinct" else (key, key)
    result["stage"] = "pair"
    attempts, responses = synchronized_pair(smoke, path, credentials, keys, payload)
    result.update(attempts=attempts, versionBefore=0)
    state, events = ledger(smoke, run)
    result["durableBeforeBoardRead"] = {
        "version": int(state["version"]["N"]), "events": len(events),
    }
    group_map = state["groups"]["M"]
    board = smoke.http(prefix + "/board", 200, token=first)
    hold_count = sum(row["status"] == "HELD" for row in board["groups"].values())
    result["ledger"] = {
        "version": int(state["version"]["N"]), "events": len(events), "holds": hold_count,
        "committedAtA": board["shelters"]["A"]["committedPlaces"], "usableAtA": board["shelters"]["A"]["usablePlaces"],
        "g4Unchanged": group_map["G4"] == original["G4"], "p2Unchanged": group_map["P2"] == original["P2"],
    }
    result["durableApprovalReceipts"] = sum(
        row["operation"]["S"] == "APPROVE_PLAN" and "payloadHash" in row for row in events
    )
    if any(row.get("failure") for row in attempts):
        raise CheckFailed("TIMEOUT" if any(row.get("failure") == "TIMEOUT" for row in attempts)
                          else "TRANSPORT_OR_BARRIER_FAILURE")
    status = sorted(row["http"] for row in attempts)
    if 429 in status:
        raise CheckFailed("THROTTLED")
    if any(code >= 500 for code in status):
        raise CheckFailed("SERVER_OR_UNKNOWN_RESULT")
    check(status == ([200, 409] if mode == "distinct" else [200, 200]), "UNEXPECTED_HTTP_OUTCOMES")
    check(result["ledger"] == {
        "version": 1, "events": 1, "holds": 1, "committedAtA": 4, "usableAtA": 0,
        "g4Unchanged": True, "p2Unchanged": True,
    } and group_map["F4"]["M"]["status"]["S"] == "HELD", "LEDGER_MISMATCH")
    winners = [i for i, data in enumerate(responses) if data.get("replayed") is False]
    check(len(winners) == 1, "EXPECTED_ONE_ORIGINAL_RECEIPT")
    index = winners[0]
    winner = responses[index]
    check(events[0]["requestId"]["S"] == winner["requestId"] and result["durableApprovalReceipts"] == 1,
          "RECEIPT_CORRELATION_MISMATCH")
    other = responses[1 - index]
    if mode == "distinct":
        check(other["code"] == "STALE_VERSION", "EXPECTED_STALE_VERSION")
    else:
        check(other["replayed"] and other["outcome"] == winner["outcome"] and
              other["originalRequestId"] == winner["requestId"], "RACING_RETRY_MISMATCH")

    result["stage"] = "receipt-verification"
    replay = smoke.http(path, 200, token=credentials[index], command_key=keys[index], body=payload)
    check(replay["replayed"] and replay["outcome"] == winner["outcome"]
          and replay["originalRequestId"] == winner["requestId"], "EXACT_RETRY_MISMATCH")
    changed = smoke.http(path, 409, token=credentials[index], command_key=keys[index],
                         body={**payload, "expectedVersion": 1})
    check(changed["code"] == "KEY_REUSED" and ledger(smoke, run) == (state, events), "RETRY_CHANGED_LEDGER")
    result["retry"] = {"originalReceipt": True, "changedBodyStatus": 409, "ledgerUnchanged": True}
    if with_trace:
        result["stage"] = "cloudwatch-correlation"
        result["trace"] = {
            "approval": smoke.trace(winner, 200, replayed=False),
            "replay": smoke.trace(replay, 200, replayed=True),
            "storedReceiptRequestAlias": smoke.alias(events[0]["requestId"]["S"]),
        }
        if mode == "distinct":
            result["trace"]["conflict"] = smoke.trace(other, 409)
    result.pop("stage")
    result.pop("durableBeforeBoardRead")
    result["passed"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("api", "origin", "table", "log-group", "revision", "source-revision"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--distinct", type=int, default=2)
    parser.add_argument("--identical", type=int, default=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 0 <= args.distinct <= 50 or not 0 <= args.identical <= 50 or not (args.distinct or args.identical):
        parser.error("Choose 0–50 pairs per mode and at least one total.")
    smoke = PhaseFiveSmoke(args)
    modes = {"distinct": args.distinct, "identical": args.identical}
    report = {
        "environment": "Deployed AWS API. Common client release barrier.", "region": args.region,
        "deploymentRevision": args.revision, "sourceRevision": args.source_revision,
        "fixtureVersion": FIXTURE_VERSION, "planned": modes, "pairs": [],
        "startedAtUtc": datetime.now(timezone.utc).isoformat(),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if smoke.http("/v1/health", 200)["revision"] != args.revision:
        parser.exit(1, "The deployed revision does not match.")
    for mode, count in modes.items():
        traced = False
        for trial in range(1, count + 1):
            result = {"alias": f"{mode}-{trial:02}", "mode": mode, "passed": False}
            try:
                run_pair(smoke, mode, result, with_trace=not traced)
                traced = traced or "trace" in result
            except CheckFailed as error:
                result["failure"] = str(error)
            except UnexpectedStatus as error:
                result["failure"] = (
                    "THROTTLED" if error.observed == 429 else
                    "SERVER_OR_UNKNOWN_RESULT" if error.observed >= 500 else "UNEXPECTED_HTTP_OUTCOME"
                )
                result["unexpectedHttp"] = error.observed
            except (TimeoutError, URLError) as error:
                result["failure"] = (
                    "TIMEOUT" if isinstance(error, TimeoutError) or isinstance(error.reason, TimeoutError)
                    else "NETWORK_ERROR"
                )
            except (RuntimeError, ValueError, KeyError, OSError) as error:
                # The generic smoke helpers can have endpoint or CLI diagnostics.
                # Do not copy those strings or identifiers into commit-ready evidence.
                result["failure"] = f"CHECK_OR_SETUP_ERROR_{type(error).__name__}"
            report["pairs"].append(result)
            report.update(
                checkedAtUtc=datetime.now(timezone.utc).isoformat(),
                passed=sum(pair["passed"] for pair in report["pairs"]),
                failed=sum(not pair["passed"] for pair in report["pairs"]),
            )
            args.output.write_text(json.dumps(report, indent=2) + "\n")
            print(f'{result["alias"]}: {"PASS" if result["passed"] else result["failure"]}', flush=True)
            time.sleep(0.7)
    return int(bool(report["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
