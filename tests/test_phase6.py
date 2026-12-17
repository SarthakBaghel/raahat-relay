from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
import unittest
from uuid import uuid4

from backend.history import query_events
from test_phase5 import PhaseFiveHarness


class PhaseSixTests(PhaseFiveHarness, unittest.TestCase):
    def action(self, group_id, action, version, actor="caretaker-a", referral=None, key=None, **extra):
        body = {"action": action, "expectedVersion": version, **extra}
        if referral is not None:
            body["referralId"] = referral
        return self.call(f"groups/{group_id}/actions", actor, "POST", body, key)

    def withdraw(self, version, offer_id, key=None):
        return self.call("shelters/A/offer", "caretaker-a", "PUT", {
            "expectedVersion": version, "action": "withdraw", "offerId": offer_id, "reason": "SITE_CLOSED",
        }, key)

    def held(self):
        group, site, _, _, receipt = self.hold()
        referral, = receipt["outcome"]["holds"]
        return group, referral["referralId"], site["offerId"]

    def double_hold(self):
        group4 = self.intake()[1]["outcome"]["groupId"]
        group3 = self.intake(1, size=3)[1]["outcome"]["groupId"]
        site = self.offer(2, offeredTotal=7)[1]["outcome"]["offerId"]
        reply = self.approve(self.call("plan")[1])[1]
        refs = {hold["groupId"]: hold["referralId"] for hold in reply["outcome"]["holds"]}
        return group4, group3, refs, site

    def test_full_handoff_capacity_scope_and_receipts(self):
        group, ref, _ = self.held()
        for action, actor in (("depart", "volunteer"), ("arrive", "caretaker-a")):
            self.assertEqual(self.action(group, action, 3, actor, ref)[1]["code"], "INVALID_TRANSITION")
        self.assertEqual(self.action(group, "accept", 3, "caretaker-b", ref)[0], 403)
        self.assertEqual(self.action(group, "accept", 3, referral="old-ref")[1]["code"], "REFERRAL_CHANGED")
        self.assertEqual(self.action(group, "accept", 3, referral=ref)[0], 200)
        self.tokens["other-volunteer"] = "z" * 43
        self.items[("AUTH#" + sha256(("z" * 43).encode()).hexdigest(), "GRANT")] = {
            "runId": "trial", "expiresAt": self.time(minutes=60), "role": "VOLUNTEER", "actorId": "other",
        }
        self.assertEqual(self.action(group, "depart", 4, "other-volunteer", ref)[0], 403)
        accepted = self.call("board", "volunteer")[1]
        self.assertEqual(accepted["permittedActions"][group], ["depart", "cancel"])
        self.assertEqual(self.action(group, "depart", 4, "volunteer", ref)[1]["outcome"]["status"], "IN_TRANSIT")
        key = uuid4().hex
        arrival = self.action(group, "arrive", 5, referral=ref, key=key)[1]
        self.assertEqual(arrival["resultingVersion"], 6)
        self.assertEqual(arrival["outcome"]["capacity"]["usablePlaces"], 0)
        self.assertEqual(arrival["outcome"]["capacity"]["committedPlaces"], 4)
        self.assertEqual(self.action(group, "arrive", 6, referral=ref)[1]["code"], "INVALID_TRANSITION")
        self.assertTrue(self.action(group, "arrive", 5, referral=ref, key=key)[1]["replayed"])
        self.assertEqual([item["operation"] for item in self.events()], [
            "CREATE_GROUP", "UPDATE_OFFER", "APPROVE_PLAN", "ACCEPT_REFERRAL", "DEPART_REFERRAL", "CONFIRM_ARRIVAL",
        ])

    def test_deadlines_through_both_routes_before_at_and_after(self):
        group, ref, _ = self.held()
        baseline = deepcopy(self.items)
        origin = self.now
        for action, actor, status in (("accept", "caretaker-a", "HELD"), ("depart", "volunteer", "ACCEPTED")):
            for first in ("OFFER_EXPIRED", "HOLD_EXPIRED"):
                for elapsed in (9, 10, 11):
                    with self.subTest(action=action, deadline=first, elapsed=elapsed):
                        self.items = deepcopy(baseline)
                        self.now = origin
                        self.board["groups"][group]["status"] = status
                        self.board["groups"][group]["referral"]["holdUntil"] = self.time(
                            seconds=10 if first == "HOLD_EXPIRED" else 20)
                        self.board["shelters"]["A"]["validUntil"] = self.time(
                            seconds=10 if first == "OFFER_EXPIRED" else 20)
                        self.now += timedelta(seconds=elapsed)
                        result, body = self.action(group, action, 3, actor, ref)
                        if elapsed == 9:
                            self.assertEqual(result, 200)
                            self.assertEqual(body["outcome"]["status"], "ACCEPTED" if action == "accept" else "IN_TRANSIT")
                        else:
                            self.assertEqual((result, body["code"]), (409, first))
                            self.assertEqual(self.events()[-1]["operation"], "RECONCILE_EXPIRY")
                            self.assertEqual(self.board["groups"][group]["status"], "OPEN")
                            self.assertNotIn("referral", self.board["groups"][group])

    def test_two_families_accept_and_decline_independently(self):
        f4, f3, refs, _ = self.double_hold()
        self.action(f4, "accept", 4, referral=refs[f4])
        accepted = deepcopy(self.board["groups"][f4])
        original = self.board["groups"][f3]["createdAt"]
        declined = self.action(f3, "decline", 5, referral=refs[f3])[1]["outcome"]
        self.assertEqual(declined["capacity"]["usablePlaces"], 3)
        self.assertEqual(self.board["groups"][f4], accepted)
        self.assertEqual(self.board["groups"][f3]["createdAt"], original)
        self.assertEqual(self.call("plan")[1]["eligibility"][f3]["A"]["reason"], "OFFER_PREVIOUSLY_DECLINED")

    def test_declines_at_two_sites_keep_both_exclusions_until_reoffer(self):
        group, ref, _ = self.held()
        self.action(group, "decline", 3, referral=ref)
        offered = self.call("shelters/B/offer", "caretaker-b", "PUT", {
            "expectedVersion": 4, "offeredTotal": 4, "category": "FAMILY",
        })[1]
        plan = self.call("plan")[1]
        self.assertEqual(plan["assignments"][0]["shelterId"], "B")
        second = self.approve(plan)[1]["outcome"]["holds"][0]["referralId"]
        self.action(group, "decline", 6, "caretaker-b", second)
        view = self.call("plan")[1]
        self.assertFalse(view["assignments"])
        self.assertEqual(view["eligibility"][group]["A"]["reason"], "OFFER_PREVIOUSLY_DECLINED")
        self.assertEqual(view["eligibility"][group]["B"]["reason"], "OFFER_PREVIOUSLY_DECLINED")
        self.call("shelters/B/offer", "caretaker-b", "PUT", {
            "expectedVersion": 7, "offeredTotal": 4, "category": "FAMILY", "offerId": offered["outcome"]["offerId"],
        })
        self.assertEqual(self.call("plan")[1]["assignments"][0]["shelterId"], "B")

    def test_walk_in_reduction_before_and_after_departure(self):
        for departed in (False, True):
            with self.subTest(departed=departed):
                self.setUp()
                group, ref, offer = self.held()
                started = self.board["groups"][group]["createdAt"]
                self.action(group, "accept", 3, referral=ref)
                if departed:
                    self.action(group, "depart", 4, "volunteer", ref)
                key = uuid4().hex
                version = 5 if departed else 4
                status, result = self.offer(version, offer, offeredTotal=3, key=key)
                self.assertEqual(status, 200)
                self.assertEqual(self.board["groups"][group]["status"], "REVIEW" if departed else "OPEN")
                self.assertEqual(self.board["groups"][group]["createdAt"], started)
                self.assertEqual(result["outcome"]["committedPlaces"], 4 if departed else 0)
                self.assertEqual(result["outcome"]["usablePlaces"], 0 if departed else 3)
                self.assertEqual(result["outcome"]["shortfallPlaces"], 1 if departed else 0)
                self.assertTrue(self.offer(version, offer, offeredTotal=3, key=key)[1]["replayed"])
                self.assertEqual(self.board["version"], version + 1)
                view = self.call("board", "volunteer")[1]
                self.assertNotIn("referral", view["groups"][group])

    def test_withdrawal_orders_and_late_replayed_acceptance(self):
        for departure_first in (False, True):
            with self.subTest(departure_first=departure_first):
                self.setUp()
                group, ref, offer = self.held()
                key = uuid4().hex
                self.action(group, "accept", 3, referral=ref, key=key)
                if departure_first:
                    self.action(group, "depart", 4, "volunteer", ref)
                    self.assertEqual(self.withdraw(4, offer)[1]["code"], "STALE_VERSION")
                    self.assertEqual(self.withdraw(5, offer)[0], 200)
                else:
                    self.assertEqual(self.withdraw(4, offer)[0], 200)
                    self.assertEqual(self.action(group, "depart", 4, "volunteer", ref)[0], 409)
                receipt = self.action(group, "accept", 3, referral=ref, key=key)[1]
                self.assertTrue(receipt["replayed"])
                self.assertEqual(receipt["outcome"]["status"], "ACCEPTED")
                current = self.call("board", "volunteer")[1]["groups"][group]
                self.assertEqual(current["status"], "REVIEW" if departure_first else "OPEN")
                self.assertNotIn("referral", current)

    def test_replacement_requires_fresh_acceptance_and_does_not_move_review_case(self):
        for departed in (False, True):
            with self.subTest(departed=departed):
                self.setUp()
                group, old_ref, offer = self.held()
                old_key = uuid4().hex
                accepted = self.action(group, "accept", 3, referral=old_ref, key=old_key)[1]
                if departed:
                    self.action(group, "depart", 4, "volunteer", old_ref)
                reduced = self.offer(5 if departed else 4, offer, offeredTotal=3)[1]
                new_offer = self.call("shelters/B/offer", "caretaker-b", "PUT", {
                    "expectedVersion": reduced["resultingVersion"], "offeredTotal": 4, "category": "FAMILY",
                })[1]
                reserved = self.call("plan")[1]
                if departed:
                    self.assertFalse(reserved["assignments"])
                    self.assertEqual(self.board["groups"][group]["referral"]["referralId"], old_ref)
                    continue
                self.assertEqual(reserved["assignments"][0]["shelterId"], "B")
                new_ref = self.approve(reserved)[1]["outcome"]["holds"][0]["referralId"]
                self.assertNotEqual(new_ref, old_ref)
                current = new_offer["resultingVersion"] + 1
                self.assertEqual(self.action(group, "depart", current, "volunteer", old_ref)[1]["code"],
                                 "REFERRAL_CHANGED")
                self.assertEqual(self.action(group, "depart", current, "volunteer", new_ref)[1]["code"],
                                 "INVALID_TRANSITION")
                self.assertEqual(self.action(group, "accept", current, "caretaker-a", new_ref)[0], 403)
                replay = self.action(group, "accept", 3, referral=old_ref, key=old_key)[1]
                self.assertEqual(replay["outcome"], accepted["outcome"])
                self.assertEqual(self.action(group, "accept", current, "caretaker-b", new_ref)[0], 200)
                self.assertEqual(self.action(group, "depart", current + 1, "volunteer", new_ref)[0], 200)
                current_board = self.call("board", "volunteer")[1]
                self.assertEqual(current_board["groups"][group]["referral"]["shelterId"], "B")
                self.assertEqual(self.action(group, "arrive", current + 2, "caretaker-b", new_ref)[0], 200)

    def test_individual_refusal_blocks_new_holds_but_preserves_other_referral(self):
        f4, f3, refs, _ = self.double_hold()
        self.action(f4, "accept", 4, referral=refs[f4])
        self.action(f4, "depart", 5, "volunteer", refs[f4])
        first = deepcopy(self.board["groups"][f3])
        self.assertEqual(self.action(f4, "refuse_arrival", 6, referral=refs[f4])[0], 422)
        self.assertEqual(self.action(f4, "refuse_arrival", 6, "caretaker-b", refs[f4], reason="AT_CAPACITY")[0], 403)
        refused = self.action(f4, "refuse_arrival", 6, referral=refs[f4], reason="AT_CAPACITY")[1]["outcome"]
        self.assertEqual(refused["status"], "REVIEW")
        self.assertEqual(refused["capacity"]["reviewReason"], "REFERRAL_REVIEW")
        self.assertEqual(self.board["groups"][f3], first)
        self.assertEqual(self.action(f3, "accept", 7, referral=refs[f3])[0], 200)
        arrived = self.action(f4, "arrive", 8, referral=refs[f4])[1]["outcome"]
        self.assertIsNone(arrived["capacity"]["reviewReason"])

    def test_cancellation_releases_once(self):
        group, ref, _ = self.held()
        key = uuid4().hex
        output = self.action(group, "cancel", 3, "volunteer", ref, key)[1]
        self.assertEqual(output["outcome"]["status"], "CANCELLED")
        self.assertTrue(self.action(group, "cancel", 3, "volunteer", ref, key)[1]["replayed"])
        self.assertEqual(self.call("board")[1]["shelters"]["A"]["usablePlaces"], 4)
        self.assertEqual(self.board["version"], 4)
        self.assertEqual(self.action(group, "cancel", 4, "volunteer")[0], 409)

    def test_coordinator_event_pages_are_ordered_scoped_and_redacted(self):
        self.held()
        for actor in ("volunteer", "caretaker-a", "foreign"):
            self.assertEqual(self.call("events", actor)[0], 403)
        first = self.call("events", query={"limit": "2"})[1]
        self.assertEqual([item["version"] for item in first["events"]], [1, 2])
        self.assertEqual(first["nextAfterVersion"], 2)
        second = self.call("events", query={"afterVersion": "2", "throughVersion": str(first["throughVersion"])})[1]
        self.assertEqual([item["version"] for item in second["events"]], [3])
        self.assertIsNone(second["nextAfterVersion"])
        self.assertFalse({"payloadHash", "responseSummary", "actorId", "SK"} & second["events"][0].keys())
        self.assertEqual(self.call("events", query={"afterVersion": "4"})[0], 400)

    def test_dynamo_queries_only_the_run_event_prefix_and_follows_pages(self):
        calls = []

        class Table:
            def query(self, **kwargs):
                calls.append(kwargs.copy())
                if "ExclusiveStartKey" not in kwargs:
                    return {"Items": [{"resultingVersion": 1}], "LastEvaluatedKey": {"SK": "EVT#seed"}}
                return {"Items": [{"resultingVersion": 2}]}

        self.assertEqual([row["resultingVersion"] for row in query_events(Table(), "trial")], [1, 2])
        self.assertEqual(calls[0]["ExpressionAttributeValues"], {":pk": "RUN#trial", ":prefix": "EVT#"})
        self.assertEqual(calls[1]["ExclusiveStartKey"], {"SK": "EVT#seed"})


if __name__ == "__main__":
    unittest.main()
