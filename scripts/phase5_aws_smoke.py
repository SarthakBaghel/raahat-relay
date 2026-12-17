"""Exercise the deployed request, caretaker offer and expiry routes."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import time
from urllib.request import Request, urlopen
from uuid import uuid4

from scripts.phase4_aws_smoke import Smoke, require
from scripts.seed_phase1 import dynamodb_value, make_run


def synthetic_board(name, now, near_expiry=None):
    board = {
        "mode": "TRIAL", "scenarioId": name, "version": 0,
        "landmarkPoints": {"market-square": {"latitude": 28, "longitude": 77}},
        "shelters": {
            "A": {"category": "FAMILY", "offerStatus": "NONE", "offeredTotal": None},
            "B": {"category": "FAMILY", "offerStatus": "NONE", "offeredTotal": None},
        },
        "groups": {},
    }
    if name == "normal":
        return board
    offer_deadline = now + timedelta(minutes=10)
    if name == "offer-near-expiry":
        offer_deadline = near_expiry
    if name == "stale-replacement":
        offer_deadline = now - timedelta(seconds=20)
    board["shelters"]["A"].update(
        offerStatus="ACTIVE", offerId="seeded-A", offeredTotal=4,
        confirmedAt=(offer_deadline - timedelta(minutes=15)).isoformat(), validUntil=offer_deadline.isoformat(),
    )
    family = {
        "creatorId": "volunteer-a", "size": 4, "requirement": "FAMILY", "landmarkId": "market-square",
        "createdAt": (now - timedelta(minutes=1)).isoformat(), "status": "OPEN", "declinedOfferIds": [],
    }
    board["groups"]["F4"] = family
    if name != "offer-near-expiry":
        hold_deadline = near_expiry if name == "hold-near-expiry" else offer_deadline
        family.update(status="HELD" if name == "hold-near-expiry" else "ACCEPTED", referral={
            "referralId": "staged-referral-a", "shelterId": "A", "offerId": "seeded-A",
            "heldAt": (hold_deadline - timedelta(minutes=5)).isoformat(), "holdUntil": hold_deadline.isoformat(),
        })
        board["groups"]["P2"] = {
            **family, "size": 2, "status": "ARRIVED",
            "referral": {"referralId": "pinned-p2", "shelterId": "B", "offerId": "historical-B"},
        }
    return board


class PhaseFiveSmoke(Smoke):
    def seed_named(self, *names):
        now = datetime.now(timezone.utc)
        expiry = now + timedelta(seconds=22)
        return self.seed_boards({name: synthetic_board(name, now, expiry) for name in names}, now)

    def seed_boards(self, boards, now):
        runs, records = {}, []
        for name, board in boards.items():
            run, items, grants, end = make_run(initial_board=board, now=now)
            runs[name] = (run, grants)
            for site_id in ("A", "B"):
                key = f"caretaker-{site_id.lower()}"
                token = secrets.token_urlsafe(32)
                grants[key] = token
                items.append({
                    "PK": "AUTH#" + sha256(token.encode()).hexdigest(), "SK": "GRANT", "runId": run,
                    "actorId": key, "role": "CARETAKER", "allowedShelterId": site_id,
                    "expiresAt": end, "revoked": False, "purgeAt": items[0]["purgeAt"],
                })
            records.extend({"PutRequest": {"Item": dynamodb_value(item)["M"]}} for item in items)
        with TemporaryDirectory(prefix="raahat-synthetic-") as directory:
            for start in range(0, len(records), 25):
                payload = Path(directory) / "items.json"
                payload.write_text(json.dumps({"RequestItems": {self.args.table: records[start:start + 25]}}))
                seeded = self.aws("dynamodb", "batch-write-item", "--cli-input-json", payload.as_uri())
                require(not seeded.get("UnprocessedItems"), "Some synthetic rows could not be seeded")
        return runs

    def preflight(self, path, method="PUT"):
        request = Request(self.args.api.rstrip("/") + path, method="OPTIONS", headers={
            "Origin": self.args.origin, "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
        })
        with urlopen(request, timeout=12) as response:
            headers = response.headers
            require(response.status == 204 and headers.get("Access-Control-Allow-Origin") == self.args.origin,
                    "Unexpected preflight status or origin")
            allowed = {value.strip().lower() for value in headers.get("Access-Control-Allow-Headers", "").split(",")}
            require(method in headers.get("Access-Control-Allow-Methods", "") and
                    {"authorization", "content-type", "idempotency-key"} <= allowed, "Method or required headers missing")
            return response.status


def board_api(smoke, trial):
    run, grants = trial

    def call(path, code=200, actor="coordinator-a", body=None, key=None, method=None):
        return smoke.http(f"/v1/runs/{run}/{path}", code, token=grants[actor], body=body,
                          command_key=key or uuid4().hex, method=method)
    return call


def normal_flow(smoke):
    trial = smoke.seed_named("normal")["normal"]
    run = trial[0]
    call = board_api(smoke, trial)
    preflight = smoke.preflight(f"/v1/runs/{run}/shelters/A/offer")
    body = {"expectedVersion": 0, "size": 4, "requirement": "FAMILY", "landmarkId": "market-square"}
    key = uuid4().hex
    created = call("groups", actor="volunteer-a", body=body, key=key)
    group = created["outcome"]["groupId"]
    replay = call("groups", actor="volunteer-a", body=body, key=key)
    require(replay["replayed"] and replay["originalRequestId"] == created["requestId"], "Group replay")
    require(call("groups", 422, actor="volunteer-a", body={**body, "size": 0})["code"] == "INVALID_GROUP",
            "Invalid size accepted")
    offer_body = {"expectedVersion": 1, "offeredTotal": 4, "category": "FAMILY"}
    path = "shelters/A/offer"
    for actor in ("volunteer-a", "caretaker-b"):
        require(call(path, 403, actor=actor, body=offer_body, method="PUT")["code"] == "ROLE_FORBIDDEN",
                "Unauthorized or cross-site offer")
    offer_key = uuid4().hex
    offered = call(path, actor="caretaker-a", body=offer_body, key=offer_key, method="PUT")
    offer = offered["outcome"]
    offer_retry = call(path, actor="caretaker-a", body=offer_body, key=offer_key, method="PUT")
    require(offer_retry["replayed"] and offer_retry["outcome"] == offer, "Offer retry changed the deadline")
    parse = datetime.fromisoformat
    require(parse(offer["validUntil"]) - parse(offer["confirmedAt"]) == timedelta(minutes=15), "Offer lifetime")
    plan = call("plan")
    require([row["groupId"] for row in plan["assignments"]] == [group], "New request did not reach the planner")
    approved = call("plans/approve", body={"expectedVersion": 2, "fingerprint": plan["fingerprint"]})
    hold, = approved["outcome"]["holds"]
    require(parse(hold["holdUntil"]) - parse(hold["heldAt"]) == timedelta(minutes=5), "Hold lifetime")
    refresh = call(path, actor="caretaker-a", method="PUT",
                   body={**offer_body, "expectedVersion": 3, "offerId": offer["offerId"]})
    require(refresh["outcome"]["offerId"] != offer["offerId"], "Replacement reused an offer ID")
    scoped = call("board", actor="caretaker-a")
    require(set(scoped["shelters"]) == {"A"} and scoped["groups"][group]["referral"]["holdUntil"] == hold["holdUntil"],
            "Caretaker read scope or hold changed after refresh")
    require("referral" not in call("board", actor="volunteer-a")["groups"][group], "Held location exposed")
    smoke.ledger(run, 4, 4)
    return {
        "putPreflight": preflight, "groupReplay": True, "offerReplay": True, "crossSiteDenied": True,
        "offerDurationSeconds": 900, "holdDurationSeconds": 300, "refreshPreservedHold": True, "version": 4,
    }


def expiry_flows(smoke):
    trials = smoke.seed_named("offer-near-expiry", "hold-near-expiry", "stale-replacement")
    offer_run, hold_run, stale_run = (trials[name][0] for name in trials)
    offer_call, hold_call, stale_call = (board_api(smoke, trials[name]) for name in trials)
    preview = offer_call("plan")
    require(len(preview["assignments"]) == 1, "Seeded offer expired before preview could be obtained")
    before = hold_call("board")
    require(before["groups"]["F4"]["status"] == "HELD" and not before["expiryCleanupPending"], "Hold was not live")
    hold_state, _ = smoke.ledger(hold_run, 0, 0)
    offer_state = smoke.ledger(offer_run, 0, 0)
    server_time = datetime.fromisoformat(before["serverTime"])
    offer_deadline = datetime.fromisoformat(preview["validUntil"])
    time.sleep(max(0, (offer_deadline - server_time).total_seconds()) + 0.5)

    rejection = offer_call("plans/approve", 409, body={"expectedVersion": 0, "fingerprint": preview["fingerprint"]})
    require(rejection["code"] == "PLAN_CHANGED" and smoke.ledger(offer_run, 0, 0) == offer_state,
            "Expired offer was not rejected side-effect free")
    view = hold_call("board")
    require(view["version"] == 0 and view["expiryCleanupPending"] and view["groups"]["F4"]["status"] == "OPEN"
            and "referral" not in view["groups"]["F4"] and view["shelters"]["A"]["freshness"] == "CONFIRMED",
            "Expired hold should be blocked while its offer is fresh")
    require(smoke.ledger(hold_run, 0, 0)[0] == hold_state, "Read persisted cleanup")
    key = uuid4().hex
    release = hold_call("reconcile", body={"expectedVersion": 0}, key=key)
    retry = hold_call("reconcile", body={"expectedVersion": 0}, key=key)
    require(release["outcome"]["releasedGroupIds"] == ["F4"] and retry["replayed"]
            and retry["outcome"] == release["outcome"], "Cleanup or replay did not release exactly once")
    noop = hold_call("reconcile", body={"expectedVersion": 1})
    require(not noop["outcome"]["previewNeeded"] and not noop["outcome"]["releasedGroupIds"], "Cleanup no-op")
    persisted, events = smoke.ledger(hold_run, 1, 1)
    require(persisted["groups"]["M"]["P2"] == hold_state["groups"]["M"]["P2"], "ARRIVED case changed")
    require(persisted["groups"]["M"]["F4"]["M"]["createdAt"] == hold_state["groups"]["M"]["F4"]["M"]["createdAt"],
            "Reopened request lost its original wait")
    require(events[0]["changes"]["L"][0]["M"]["reason"]["S"] == "HOLD_EXPIRED", "Hold expiry reason")

    path = "shelters/A/offer"
    replacement = {"expectedVersion": 0, "offerId": "seeded-A", "offeredTotal": 4, "category": "FAMILY"}
    stale = stale_call(path, 409, actor="caretaker-a", body=replacement, method="PUT")
    require(stale["code"] == "BOARD_RECONCILED", "Expired offer replaced before reconciliation")
    cleaned, events = smoke.ledger(stale_run, 1, 1)
    require(events[0]["changes"]["L"][0]["M"]["reason"]["S"] == "OFFER_EXPIRED"
            and "referral" not in cleaned["groups"]["M"]["F4"]["M"], "Expired old attempt was retained")
    fresh = stale_call(path, actor="caretaker-a", body={**replacement, "expectedVersion": 1}, method="PUT")
    final, _ = smoke.ledger(stale_run, 2, 2)
    require(final["groups"] == cleaned["groups"] and fresh["outcome"]["offerId"] != "seeded-A", "Replacement revived hold")
    return {
        "shortDeadlines": "Synthetic fixture deadlines evaluated against live API server time",
        "expiredOfferHttp": 409, "expiredOfferVersion": 0, "heldGroupProjectedOpenWhileOfferFresh": True,
        "readWasSideEffectFree": True, "expiryEventCount": 1, "originalWaitPreserved": True,
        "pinnedArrivalPreserved": True, "noopReconciliation": True, "retryReturnedOriginalRelease": True,
        "replacementReconciledFirstHttp": 409, "replacementRevivedHold": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("api", "origin", "table", "revision"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    smoke = PhaseFiveSmoke(args)
    require(smoke.http("/v1/health", 200)["revision"] == args.revision, "Unexpected AWS build revision")
    result = {"environment": "Deployed AWS API", "region": args.region, "deploymentRevision": args.revision,
              "requestsAndOffers": normal_flow(smoke), "expiry": expiry_flows(smoke),
              "checkedAtUtc": datetime.now(timezone.utc).isoformat()}
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print("Phase 5 AWS smoke passed creation, scoped offers, live expiry, reconciliation, and retry.")


if __name__ == "__main__":
    main()
