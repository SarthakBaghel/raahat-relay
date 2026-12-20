import hashlib
import json
import unittest
from decimal import Decimal
from datetime import datetime, timezone

from backend.handler import handle


class PhaseOneTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 17, 6, tzinfo=timezone.utc)
        self.expires = "2026-12-17T12:00:00+00:00"
        self.token = "a" * 43
        self.grant = {
            "runId": "trial-a", "actorId": "v1", "role": "VOLUNTEER",
            "expiresAt": self.expires,
        }
        self.board = {
            "expiresAt": self.expires, "version": Decimal(0), "mode": "TRIAL",
            "groups": {
                "F4": {"creatorId": "v1", "status": "OPEN", "size": Decimal(4)},
                "F2": {"creatorId": "v2", "status": "OPEN", "size": Decimal(2)},
            },
            "shelters": {"A": {"offerStatus": "NONE", "offeredTotal": None}},
        }
        self.items = {
            (f"AUTH#{hashlib.sha256(self.token.encode()).hexdigest()}", "GRANT"): self.grant,
            ("RUN#trial-a", "STATE"): self.board,
        }

    def request(self, path="/v1/runs/trial-a/board", token=None, method="GET", clock=None):
        event = {
            "rawPath": path,
            "requestContext": {"http": {"method": method}, "requestId": "test-request"},
            "headers": {"Authorization": f"Bearer {token}"} if token else {},
        }
        response = handle(event, lambda *key: self.items.get(key), self.now, clock=clock)
        self.assertEqual(response["headers"]["x-request-id"], "test-request")
        self.assertEqual(response["headers"]["cache-control"], "no-store")
        return response["statusCode"], json.loads(response["body"])

    def test_public_health(self):
        status, payload = self.request("/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(set(payload), {"status", "revision"})

    def test_missing_or_unknown_grant(self):
        self.assertEqual(self.request()[0], 401)
        self.assertEqual(self.request(token="b" * 43)[0], 401)

    def test_cross_run_reads_are_denied(self):
        self.assertEqual(self.request("/v1/runs/other/board", self.token)[0], 403)

    def test_volunteer_sees_own_group(self):
        status, payload = self.request(token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(payload["groups"], {"F4": {"size": 4, "status": "OPEN"}})
        self.assertEqual(payload["shelters"], {})

    def test_coordinator_sees_the_run(self):
        self.grant["role"] = "COORDINATOR"
        status, payload = self.request(token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(set(payload["groups"]), {"F4", "F2"})
        self.assertEqual(set(payload["shelters"]), {"A"})

    def test_expired_revoked_and_unrecognized_roles(self):
        self.grant["expiresAt"] = self.now.isoformat()
        self.assertEqual(self.request(token=self.token)[0], 401)
        self.grant["expiresAt"] = self.expires
        self.grant["revoked"] = True
        self.assertEqual(self.request(token=self.token)[0], 401)
        self.grant["revoked"] = False
        self.grant["role"] = "UNKNOWN"
        self.assertEqual(self.request(token=self.token)[0], 403)

    def test_expired_run(self):
        self.board["expiresAt"] = self.now.isoformat()
        self.assertEqual(self.request(token=self.token)[0], 404)

    def test_grant_expires_while_reading_board(self):
        self.board["expiresAt"] = "2026-12-18T00:00:00+00:00"
        readings = iter([self.now, datetime.fromisoformat(self.expires)])
        status, body = self.request(token=self.token, clock=readings.__next__)
        self.assertEqual((status, body["code"]), (401, "AUTH_INVALID"))
        self.assertNotIn("groups", body)

    def test_mismatched_invitation_scope_cannot_read_board(self):
        for role, site in (("VOLUNTEER", "A"), ("COORDINATOR", "A"), ("CARETAKER", "missing")):
            with self.subTest(role=role):
                self.grant.update(role=role, allowedShelterId=site)
                status, body = self.request(token=self.token)
                self.assertEqual(status, 403)
                self.assertNotIn("groups", body)

    def test_board_remains_read_only(self):
        self.assertEqual(self.request(token=self.token, method="POST")[0], 404)


if __name__ == "__main__":
    unittest.main()
