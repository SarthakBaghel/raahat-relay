from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import unittest

from backend.handler import handle
from backend.reservation import TransactionConflict, TransactionUnknown
from scripts.phase4_cases import fixture


class PhaseTwoTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 17, 6, tzinfo=timezone.utc)
        self.board_key = ("RUN#trial", "STATE")
        self.tokens = {name: character * 43 for name, character in zip(
            ("first", "second", "volunteer", "foreign"), "abcd",
        )}
        self.grant_keys = {
            name: ("AUTH#" + sha256(token.encode()).hexdigest(), "GRANT")
            for name, token in self.tokens.items()
        }
        self.command_key = "phase2-test-key-a"
        self.items = {
            self.board_key: {
                "PK": "RUN#trial", "SK": "STATE",
                "expiresAt": self.future(60), "purgeAt": 9999999999,
                "version": Decimal(0), "mode": "TRIAL",
                "groups": {"F4": {
                    "creatorId": "volunteer", "size": Decimal(4), "status": "OPEN",
                    "requirement": "FAMILY",
                }},
                "shelters": {"A": {
                    "category": "FAMILY", "offeredTotal": Decimal(4), "offerStatus": "ACTIVE",
                    "offerId": "offer-a", "validUntil": self.future(15),
                }},
            },
        }
        for name, key in self.grant_keys.items():
            self.items[key] = {
                "actorId": name, "runId": "other" if name == "foreign" else "trial",
                "expiresAt": self.future(60), "revoked": False,
                "role": "VOLUNTEER" if name == "volunteer" else "COORDINATOR",
            }

    def future(self, minutes):
        return (self.now + timedelta(minutes=minutes)).isoformat()

    def read(self, *key):
        return deepcopy(self.items.get(key))

    def write(self, state, event, grant, auth_key, version, checked_at):
        if self.items[(auth_key, "GRANT")].get("revoked"):
            raise TransactionConflict
        key = (event["PK"], event["SK"])
        if self.items[self.board_key]["version"] != version or key in self.items:
            raise TransactionConflict
        self.items[self.board_key] = state
        self.items[key] = event

    def request(self, route="plan", actor="first", body=None, key=None, request_id="test-request"):
        method = "POST" if route == "plans/approve" else "GET"
        headers = {}
        if actor:
            headers["authorization"] = "Bearer " + self.tokens[actor]
        if key:
            headers["idempotency-key"] = key
        response = handle({
            "rawPath": "/v1/runs/trial/" + route, "headers": headers,
            "body": json.dumps(body), "requestContext": {"http": {"method": method}, "requestId": request_id},
        }, self.read, self.now, self.write, lambda: self.now)
        return response["statusCode"], json.loads(response["body"])

    def command(self):
        status, plan = self.request()
        self.assertEqual(status, 200)
        return {"expectedVersion": plan["version"], "fingerprint": plan["fingerprint"]}

    def approval(self, body, actor="first", key=None, request_id="winner"):
        return self.request("plans/approve", actor, body, key or self.command_key, request_id)

    def test_two_previews_share_fingerprint_and_leave_state_unmodified(self):
        before = deepcopy(self.items)
        first, second = self.request(), self.request(actor="second")
        self.assertEqual(first[0], second[0])
        for field in ("version", "assignments", "fingerprint", "comparisons", "eligibility"):
            self.assertEqual(first[1][field], second[1][field])
        self.assertEqual(first[1]["assignments"][0]["groupId"], "F4")
        self.assertEqual(before, self.items)

    def test_auth_and_input_validation(self):
        self.assertEqual(self.request(actor=None)[0], 401)
        self.assertEqual(self.request(actor="foreign")[0], 403)
        self.assertEqual(self.request(actor="volunteer")[0], 403)
        body = self.command()
        self.assertEqual(self.approval(body, "volunteer")[0], 403)
        self.assertEqual(self.request("plans/approve", body=body)[0], 400)
        self.assertEqual(self.approval({**body, "groupId": "G4"})[0], 400)
        self.assertEqual(self.approval({**body, "expectedVersion": False})[0], 400)
        self.assertEqual(self.approval({**body, "fingerprint": "f" * 64})[1]["code"], "PLAN_CHANGED")

    def test_ordered_approval_and_retries_leave_one_hold_and_event(self):
        body = self.command()
        _, first = self.approval(body)
        self.assertFalse(first["replayed"])
        self.assertEqual(first["resultingVersion"], 1)
        _, stale = self.approval(body, "second", "phase2-test-key-b")
        self.assertEqual(stale["code"], "STALE_VERSION")
        self.assertEqual(self.approval(body, "second")[0], 403)
        _, ret = self.approval(body, request_id="retry")
        self.assertTrue(ret["replayed"])
        self.assertEqual(ret["outcome"], first["outcome"])
        self.assertEqual(ret["originalRequestId"], "winner")
        self.assertEqual(ret["requestId"], "retry")
        self.assertEqual(self.approval({**body, "expectedVersion": 1})[1]["code"], "KEY_REUSED")
        _, board = self.request("board")
        self.assertEqual(board["groups"]["F4"]["status"], "HELD")
        self.assertEqual(board["shelters"]["A"]["committedPlaces"], 4)
        self.assertEqual(board["shelters"]["A"]["usablePlaces"], 0)
        self.assertEqual(board["version"], 1)
        self.assertEqual(sum(sk.startswith("EVT#") for _, sk in self.items), 1)

    def test_directory_snapshot_without_offer_cannot_create_hold(self):
        fixture = Path(__file__).resolve().parents[1] / "fixtures" / "directory_only.json"
        self.items[self.board_key].update(json.loads(fixture.read_text()))
        before = deepcopy(self.items)
        status, plan = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(plan["assignments"], [])
        result = self.approval({"expectedVersion": plan["version"], "fingerprint": plan["fingerprint"]})
        self.assertEqual(result[0], 409)
        self.assertEqual(result[1]["code"], "PLAN_CHANGED")
        self.assertEqual(self.items, before)

    def test_approval_before_at_and_after_offer_expiry(self):
        command = self.command()
        deadline = self.now + timedelta(minutes=15)
        original = deepcopy(self.items)
        for delta, expected in ((-1, 200), (0, 409), (1, 409)):
            with self.subTest(seconds_from_expiry=delta):
                self.items = deepcopy(original)
                self.now = deadline + timedelta(seconds=delta)
                status, outcome = self.approval(command)
                self.assertEqual(status, expected)
                if status == 200:
                    self.assertEqual(outcome["outcome"]["holds"][0]["holdUntil"], deadline.isoformat())
                    self.assertEqual(self.items[self.board_key]["version"], 1)
                else:
                    self.assertEqual(outcome["code"], "PLAN_CHANGED")
                    self.assertEqual(self.request()[1]["assignments"], [])
                    self.assertEqual(self.items, original)

    def test_hold_uses_earlier_deadline(self):
        self.items[self.board_key]["shelters"]["A"]["validUntil"] = self.future(2)
        _, approved = self.approval(self.command())
        self.assertEqual(approved["outcome"]["holds"][0]["holdUntil"], self.future(2))

    def test_approval_at_pinned_deadline_releases_once_without_new_holds(self):
        board = self.items[self.board_key]
        board.update(fixture("last-four", self.now))
        pinned = board["groups"]["P2"]
        pinned["status"] = "ACCEPTED"
        pinned["referral"]["holdUntil"] = self.future(1)
        command = self.command()
        self.now += timedelta(minutes=1)
        status, outcome = self.approval(command)
        self.assertEqual((status, outcome["code"]), (409, "BOARD_RECONCILED"))
        self.assertEqual(self.approval(command)[1]["code"], "STALE_VERSION")
        current = self.items[self.board_key]
        self.assertEqual(current["version"], 1)
        self.assertTrue(all(group["status"] == "OPEN" for group in current["groups"].values()))
        self.assertEqual([item["operation"] for (_, sk), item in self.items.items() if sk.startswith("EVT#")],
                         ["RECONCILE_EXPIRY"])

    def test_expired_grant_cannot_recover_receipt(self):
        body = self.command()
        self.assertEqual(self.approval(body)[0], 200)
        self.items[self.grant_keys["first"]]["revoked"] = True
        self.assertEqual(self.approval(body)[0], 401)

    def test_revocation_after_initial_read_prevents_write(self):
        body = self.command()
        real_write = self.write

        def revoke_then_write(*args):
            self.items[self.grant_keys["first"]]["revoked"] = True
            real_write(*args)

        self.write = revoke_then_write
        self.assertEqual(self.approval(body)[0], 401)
        self.assertEqual(self.items[self.board_key]["version"], 0)
        self.assertFalse(any(sk.startswith("EVT#") for _, sk in self.items))

    def test_unknown_result_after_commit_can_recover_original(self):
        command = self.command()
        real_write = self.write

        def lose_result(*args):
            real_write(*args)
            raise TransactionUnknown

        self.write = lose_result
        self.assertEqual(self.approval(command)[0], 503)
        status, replay = self.approval(command, request_id="retry")
        self.assertEqual(status, 200)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["originalRequestId"], "winner")
        self.assertEqual(self.items[self.board_key]["version"], 1)

    def test_batch_expiry_cannot_approve_a_partial_plan(self):
        board = fixture("fifteen", self.now)
        board["shelters"]["A"]["validUntil"] = self.future(2)
        self.items[self.board_key].update(board)
        body = self.command()
        self.now += timedelta(minutes=2)
        unchanged = deepcopy(self.items)
        status, result = self.approval(body)
        self.assertEqual((status, result["code"]), (409, "PLAN_CHANGED"))
        self.assertEqual(self.items, unchanged)

    def test_full_batch_creates_one_event_and_replays_all_holds(self):
        self.items[self.board_key].update(fixture("fifteen", self.now))
        body = self.command()
        status, approved = self.approval(body)
        self.assertEqual(status, 200)
        holds = approved["outcome"]["holds"]
        self.assertEqual(len(holds), 4)
        self.assertEqual(sum(row["size"] for row in holds), 15)
        committed = deepcopy(self.items)
        self.assertEqual(sum(sk.startswith("EVT#") for _, sk in committed), 1)
        _, replay = self.approval(body, request_id="retry")
        self.assertEqual(replay["outcome"]["holds"], holds)
        self.assertTrue(replay["replayed"])
        self.assertEqual(self.items, committed)

    def test_same_key_receipt_appears_between_ledger_reads(self):
        command = self.command()
        real_read = self.read

        def concurrent_receipt(*key):
            item = real_read(*key)
            if key[1].startswith("EVT#") and item is None:
                self.read = real_read
                self.assertEqual(self.approval(command, request_id="winner")[0], 200)
            return item

        self.read = concurrent_receipt
        status, recovered = self.approval(command, request_id="overlap")
        self.assertEqual(status, 200)
        self.assertTrue(recovered["replayed"])
        self.assertEqual(recovered["originalRequestId"], "winner")
        self.assertEqual(self.items[self.board_key]["version"], 1)
        self.assertEqual(sum(sk.startswith("EVT#") for _, sk in self.items), 1)

    def test_conflict_inside_transaction_cannot_overwrite_winner(self):
        command = self.command()
        real_write = self.write

        def insert_winner(*args):
            self.write = real_write
            self.assertEqual(self.approval(command, "second", "phase2-test-key-b")[0], 200)
            real_write(*args)

        self.write = insert_winner
        self.assertEqual(self.approval(command)[1]["code"], "STALE_VERSION")
        self.assertEqual(self.items[self.board_key]["version"], 1)
        self.assertEqual(sum(sk.startswith("EVT#") for _, sk in self.items), 1)


if __name__ == "__main__":
    unittest.main()
