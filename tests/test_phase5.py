from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import unittest
from uuid import uuid4

from backend.deadlines import deadline_label, predeparture_deadline_issue
from backend.handler import handle
from backend.reservation import TransactionConflict


class PhaseFiveTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 18, 3, 0, tzinfo=timezone.utc)
        self.tokens = dict(zip(("coordinator", "volunteer", "caretaker-a", "caretaker-b", "foreign"), "abcde"))
        self.tokens = {actor: char * 43 for actor, char in self.tokens.items()}
        self.board_key = ("RUN#trial", "STATE")
        self.items = {self.board_key: {
            "PK": self.board_key[0], "SK": "STATE", "version": 0, "mode": "TRIAL",
            "expiresAt": self.time(minutes=60), "purgeAt": 9999999999,
            "landmarkPoints": {"square": {"latitude": 28, "longitude": 77}},
            "groups": {},
            "shelters": {
                "A": {"category": "FAMILY", "offerStatus": "NONE", "offeredTotal": None},
                "B": {"category": "FAMILY", "offerStatus": "NONE", "offeredTotal": None},
            },
        }}
        roles = ("COORDINATOR", "VOLUNTEER", "CARETAKER", "CARETAKER", "COORDINATOR")
        for (actor, token), role in zip(self.tokens.items(), roles):
            key = ("AUTH#" + sha256(token.encode()).hexdigest(), "GRANT")
            grant = {"runId": "other" if actor == "foreign" else "trial", "role": role,
                     "actorId": actor, "expiresAt": self.time(minutes=60), "revoked": False}
            if role == "CARETAKER":
                grant["allowedShelterId"] = actor[-1].upper()
            self.items[key] = grant

    def time(self, **delta):
        return (self.now + timedelta(**delta)).isoformat()

    @property
    def board(self):
        return self.items[self.board_key]

    def events(self):
        return [row for (_, key), row in self.items.items() if key.startswith("EVT#")]

    def read(self, *key):
        return deepcopy(self.items.get(key))

    def commit(self, state, event, grant, auth_key, version, checked_at):
        receipt = (event["PK"], event["SK"])
        if self.board["version"] != version or receipt in self.items or self.items[(auth_key, "GRANT")] != grant:
            raise TransactionConflict
        self.items[self.board_key] = state
        self.items[receipt] = event

    def call(self, route, actor="coordinator", method="GET", body=None, key=None):
        headers = {"authorization": "Bearer " + self.tokens[actor]} if actor else {}
        if body is not None:
            headers["idempotency-key"] = key or uuid4().hex
        response = handle({
            "rawPath": "/v1/runs/trial/" + route, "headers": headers, "body": json.dumps(body),
            "requestContext": {"http": {"method": method}, "requestId": uuid4().hex},
        }, self.read, self.now, self.commit, lambda: self.now)
        return response["statusCode"], json.loads(response["body"])

    def intake(self, version=0, actor="volunteer", key=None, **overrides):
        body = {"expectedVersion": version, "size": 4, "requirement": "FAMILY", "landmarkId": "square", **overrides}
        return self.call("groups", actor, "POST", body, key)

    def offer(self, version, offer_id=None, actor="caretaker-a", key=None, **overrides):
        body = {"expectedVersion": version, "offeredTotal": 4, "category": "FAMILY", **overrides}
        if offer_id:
            body["offerId"] = offer_id
        return self.call("shelters/A/offer", actor, "PUT", body, key)

    def approve(self, plan, key=None):
        body = {"expectedVersion": plan["version"], "fingerprint": plan["fingerprint"]}
        return self.call("plans/approve", "coordinator", "POST", body, key)

    def reconcile(self, version, key=None):
        return self.call("reconcile", "coordinator", "POST", {"expectedVersion": version}, key)

    def hold(self):
        group = self.intake()[1]["outcome"]["groupId"]
        site = self.offer(1)[1]["outcome"]
        plan = self.call("plan")[1]
        key = uuid4().hex
        status, receipt = self.approve(plan, key)
        self.assertEqual(status, 200)
        return group, site, plan, key, receipt

    def test_group_and_offer_validate_scope_and_replay(self):
        key = uuid4().hex
        self.assertEqual(self.intake(actor="caretaker-a")[0], 403)
        self.assertEqual(self.intake(actor="foreign")[0], 403)
        self.assertEqual(self.intake(size=0)[0], 422)
        self.assertEqual(self.intake(landmarkId="not-a-trial-place")[0], 422)
        status, first = self.intake(key=key)
        self.assertEqual(status, 200)
        self.assertEqual(self.intake(key=key, size=5)[1]["code"], "KEY_REUSED")
        self.assertEqual(self.intake(actor="coordinator", key=key)[0], 403)
        self.assertEqual(self.intake(key=key)[1]["outcome"], first["outcome"])
        self.assertEqual(self.offer(1, actor="caretaker-b")[0], 403)
        self.assertEqual(self.offer(1, category="GENERAL")[0], 422)
        self.assertEqual(self.offer(1, offeredTotal=-1)[0], 422)
        offer_key = uuid4().hex
        status, first_offer = self.offer(1, key=offer_key)
        self.assertEqual(status, 200)
        self.assertEqual(first_offer["outcome"]["validUntil"], self.time(minutes=15))
        self.assertEqual(self.offer(2)[1]["code"], "OFFER_CHANGED")
        self.now += timedelta(minutes=1)
        replay = self.offer(1, key=offer_key)[1]
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["outcome"], first_offer["outcome"])
        self.assertEqual(self.board["version"], 2)

    def test_offer_expiry_without_version_change(self):
        self.intake()
        self.offer(1)
        plan = self.call("plan")[1]
        saved = deepcopy(self.items)
        origin = self.now
        for seconds, allowed in ((899, True), (900, False), (901, False)):
            self.items = deepcopy(saved)
            self.now = origin + timedelta(seconds=seconds)
            status, body = self.approve(plan)
            self.assertEqual(status, 200 if allowed else 409)
            if not allowed:
                self.assertEqual(body["code"], "PLAN_CHANGED")
                self.assertEqual(self.items, saved)

    def test_offer_warning_boundary(self):
        self.intake()
        self.offer(1)
        origin = self.now
        for seconds, label in ((779, "CONFIRMED"), (780, "EXPIRING"), (899, "EXPIRING"), (900, "STALE")):
            self.now = origin + timedelta(seconds=seconds)
            self.assertEqual(deadline_label(self.board["shelters"]["A"], self.now), label)

    def test_hold_and_offer_guard_for_held_and_accepted_at_each_boundary(self):
        group_id, _, _, _, _ = self.hold()
        for status in ("HELD", "ACCEPTED"):
            for offer_first in (False, True):
                group = self.board["groups"][group_id]
                group["status"] = status
                group["referral"]["holdUntil"] = self.time(seconds=20 if offer_first else 10)
                self.board["shelters"]["A"]["validUntil"] = self.time(seconds=10 if offer_first else 20)
                for offset in (9, 10, 11):
                    reason = predeparture_deadline_issue(self.board, group, self.now + timedelta(seconds=offset))
                    self.assertEqual(reason, None if offset == 9 else ("OFFER_EXPIRED" if offer_first else "HOLD_EXPIRED"))

    def test_expired_read_does_not_write_and_exact_retry_precedes_cleanup(self):
        group, site, stale_plan, key, original = self.hold()
        requested_at = self.board["groups"][group]["createdAt"]
        self.now += timedelta(minutes=5)
        state = deepcopy(self.items)
        view = self.call("board", "volunteer")[1]
        self.assertTrue(view["expiryCleanupPending"])
        self.assertEqual(view["groups"][group]["status"], "OPEN")
        self.assertNotIn("referral", view["groups"][group])
        self.assertEqual(self.call("plan")[1]["dueGroupIds"], [group])
        self.assertEqual(self.approve(stale_plan, key)[1]["outcome"], original["outcome"])
        self.assertEqual(self.items, state)
        key = uuid4().hex
        first = self.reconcile(3, key)[1]
        self.assertEqual(first["outcome"]["releasedGroupIds"], [group])
        self.assertEqual(self.reconcile(3, key)[1]["outcome"], first["outcome"])
        self.assertEqual(self.reconcile(4)[1]["outcome"]["releasedGroupIds"], [])
        self.assertEqual(self.board["version"], 4)
        self.assertEqual(len(self.events()), 4)
        self.assertEqual(self.board["groups"][group]["createdAt"], requested_at)
        self.assertEqual(self.board["shelters"]["A"]["offerId"], site["offerId"])

    def test_replacing_expired_offer_releases_once_without_reviving_hold(self):
        group, site, _, _, _ = self.hold()
        self.now += timedelta(minutes=15)
        key = uuid4().hex
        status, refusal = self.offer(3, site["offerId"], key=key)
        self.assertEqual((status, refusal["code"]), (409, "BOARD_RECONCILED"))
        self.assertEqual(len(self.events()), 4)
        self.assertEqual(self.board["groups"][group]["status"], "OPEN")
        self.assertNotIn("referral", self.board["groups"][group])
        status, latest = self.offer(4, site["offerId"])
        self.assertEqual(status, 200)
        self.assertNotEqual(latest["outcome"]["offerId"], site["offerId"])
        self.assertEqual(self.board["groups"][group]["status"], "OPEN")
        self.assertEqual([event["operation"] for event in self.events()].count("RECONCILE_EXPIRY"), 1)

    def test_competing_reconciliation_releases_only_once(self):
        group, _, _, _, _ = self.hold()
        self.now += timedelta(minutes=5)
        real_commit = self.commit

        def commit_after_other_coordinator(*args):
            self.commit = real_commit
            status, result = self.reconcile(3)
            self.assertEqual(status, 200)
            self.assertEqual(result["outcome"]["releasedGroupIds"], [group])
            real_commit(*args)

        self.commit = commit_after_other_coordinator
        status, result = self.reconcile(3)
        self.assertEqual((status, result["code"]), (409, "STALE_VERSION"))
        self.assertEqual(self.board["version"], 4)
        self.assertEqual([event["operation"] for event in self.events()].count("RECONCILE_EXPIRY"), 1)

    def test_refresh_preserves_hold_and_arrival_and_rejects_undercut(self):
        group, site, _, _, _ = self.hold()
        referral = deepcopy(self.board["groups"][group]["referral"])
        status, too_small = self.offer(3, site["offerId"], offeredTotal=3)
        self.assertEqual((status, too_small["code"]), (409, "COMMITMENTS_EXCEED_OFFER"))
        self.now += timedelta(minutes=1)
        self.assertEqual(self.offer(3, site["offerId"])[0], 200)
        self.assertEqual(self.board["groups"][group]["referral"], referral)
        self.board["groups"][group]["status"] = "ARRIVED"
        self.now += timedelta(minutes=20)
        self.assertEqual(self.reconcile(4)[1]["outcome"]["releasedGroupIds"], [])
        self.assertEqual(self.board["groups"][group]["status"], "ARRIVED")


if __name__ == "__main__":
    unittest.main()
