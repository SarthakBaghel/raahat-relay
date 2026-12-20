from copy import deepcopy
from datetime import timedelta
from itertools import product
import random
import unittest

from backend.planner import LIMIT, METHODS, PlanningLimit, exact, solve
from backend.reservation import preview
from scripts.phase4_cases import REFERENCE_TIME, fixture, report


class PlannerTests(unittest.TestCase):
    def test_planned_batches_and_staggered_commitments(self):
        cases = report()["cases"]
        bench = cases["fifteen"]["batch"]
        for method in METHODS:
            for site in bench[method]["sites"].values():
                self.assertEqual(
                    site["committedPlaces"] + site["freeRemainder"] + sum(x["size"] for x in site["proposedGroups"]),
                    site["offeredTotal"],
                )
        self.assertEqual(
            [bench["nearestFirst"]["sites"][site]["freeRemainder"] for site in ("A", "B")], [2, 1],
        )

    def test_tie_and_300_metre_detour(self):
        row = preview("nine", fixture("nine", REFERENCE_TIME), REFERENCE_TIME)
        self.assertTrue(row["tradeOffs"]["bestFit"]["sameAssignments"])
        self.assertEqual(row["tradeOffs"]["bestFit"]["additionalPeople"], 0)
        changed = {entry["groupId"]: entry for entry in row["tradeOffs"]["nearestFirst"]["changedAssignments"]}
        self.assertEqual(changed["P2"]["toDistanceMetres"] - changed["P2"]["fromDistanceMetres"], 300)
        self.assertEqual(row["tradeOffs"]["nearestFirst"]["additionalPeople"], 4)

    def test_thursday_gate_exclusions_and_pinned_arrival(self):
        board = fixture("last-four", REFERENCE_TIME)
        before = deepcopy(board)
        row = preview("last-four", board, REFERENCE_TIME)
        self.assertEqual([item["groupId"] for item in row["assignments"]], ["F4"])
        self.assertEqual(row["pending"][0]["groupId"], "G4")
        self.assertEqual(row["pending"][0]["reason"], "ELIGIBLE_WAITING_IN_PLAN")
        self.assertIsNone(row["pending"][0]["verifiedTradeOff"])
        self.assertEqual(row["eligibility"]["G4"]["B"]["reason"], "OFFER_EXPIRED")
        self.assertEqual(row["comparisons"]["raahat"]["sites"]["C"]["committedPlaces"], 2)
        self.assertEqual(board, before)

    def test_fairness_warning_and_confirmed_alternative(self):
        board = fixture("fairness", REFERENCE_TIME)
        original = board["groups"]["F4"]["createdAt"]
        row = preview("fairness", board, REFERENCE_TIME)
        pending, = row["pending"]
        self.assertEqual(pending["originalRequestedAt"], original)
        self.assertEqual(pending["waitSeconds"], 1200)
        self.assertTrue(pending["olderWaitAlert"])
        self.assertEqual(pending["verifiedTradeOff"], {
            "objective": "WHOLE_GROUP_COUNT", "shelterId": "A",
            "newerGroupIds": ["P2a", "P2b"], "peopleInEitherOption": 4,
        })
        self.assertTrue(preview("fairness", board, REFERENCE_TIME + timedelta(seconds=10))["pending"][0]["olderWaitAlert"])
        board["shelters"]["A"].update(offeredTotal=8, offerId="new")
        self.assertEqual(preview("fairness", board, REFERENCE_TIME)["pending"], [])

    def test_preview_expires_with_pinned_commitment_even_at_full_site(self):
        for status in ("HELD", "ACCEPTED"):
            for first in ("hold", "offer"):
                with self.subTest(status=status, first=first):
                    board = fixture("last-four", REFERENCE_TIME)
                    group = board["groups"]["P2"]
                    group["status"] = status
                    early = REFERENCE_TIME + timedelta(seconds=30)
                    later = REFERENCE_TIME + timedelta(minutes=4)
                    group["referral"]["holdUntil"] = (early if first == "hold" else later).isoformat()
                    board["shelters"]["C"]["validUntil"] = (early if first == "offer" else later).isoformat()
                    before = deepcopy(board)
                    plan = preview("trial", board, REFERENCE_TIME)
                    self.assertEqual(plan["validUntil"], early.isoformat())
                    self.assertEqual(plan["assignments"][0]["groupId"], "F4")
                    self.assertEqual(preview("trial", board, early)["dueGroupIds"], ["P2"])
                    self.assertEqual(board, before)

    def test_age_threshold_does_not_change_fingerprint(self):
        board = fixture("fairness", REFERENCE_TIME)
        board["groups"]["F4"]["createdAt"] = (REFERENCE_TIME - timedelta(seconds=899)).isoformat()
        early = preview("fairness", board, REFERENCE_TIME)
        late = preview("fairness", board, REFERENCE_TIME + timedelta(seconds=1))
        self.assertFalse(early["pending"][0]["olderWaitAlert"])
        self.assertTrue(late["pending"][0]["olderWaitAlert"])
        self.assertEqual(early["fingerprint"], late["fingerprint"])

    def test_offer_exclusions_use_same_inputs_for_all_methods(self):
        mutations = [
            ({"offeredTotal": 3}, "INSUFFICIENT_PLACES"), ({"offerStatus": "WITHDRAWN"}, "OFFER_WITHDRAWN"),
            ({"validUntil": REFERENCE_TIME.isoformat()}, "OFFER_EXPIRED"),
            ({"category": "GENERAL"}, "CATEGORY_MISMATCH"),
            ({"categoryRestriction": "Needs manual review"}, "CATEGORY_RESTRICTED"),
            ({"reviewReason": "Check"}, "SITE_REVIEW"),
        ]
        for changes, reason in mutations:
            with self.subTest(reason=reason):
                board = fixture("last-four", REFERENCE_TIME)
                board["shelters"]["A"].update(changes)
                result = preview("trial", board, REFERENCE_TIME)
                self.assertEqual(result["eligibility"]["F4"]["A"]["reason"], reason)
                self.assertTrue(all(not policy["assignments"] for policy in result["comparisons"].values()))
        board = fixture("last-four", REFERENCE_TIME)
        board["groups"]["F4"]["declinedOfferIds"] = ["offer-A"]
        row = preview("trial", board, REFERENCE_TIME)
        self.assertEqual(row["eligibility"]["F4"]["A"]["reason"], "OFFER_PREVIOUSLY_DECLINED")
        self.assertEqual(row["assignments"][0]["groupId"], "G4")

    def test_distance_and_stable_ids_in_reversed_input_order(self):
        board = fixture("nine", REFERENCE_TIME)
        board["groups"] = {"F4": board["groups"]["F4"]}
        board["shelters"]["B"]["offeredTotal"] = 4
        board["groups"]["F4"]["distanceMetres"] = {"A": 600, "B": 200}
        self.assertEqual(preview("trial", board, REFERENCE_TIME)["assignments"][0]["shelterId"], "B")
        board["groups"]["F4"]["distanceMetres"]["A"] = 200
        reversed_board = {**board, "shelters": dict(reversed(list(board["shelters"].items())))}
        expected = preview("trial", board, REFERENCE_TIME)
        self.assertEqual(expected["assignments"][0]["shelterId"], "A")
        self.assertEqual(expected["fingerprint"], preview("trial", reversed_board, REFERENCE_TIME)["fingerprint"])

    def test_worst_size_is_bounded_and_invalid_boards_are_rejected(self):
        board = fixture("fifteen", REFERENCE_TIME)
        template = board["groups"]["H3a"]
        board["groups"] = {f"G{i}": deepcopy(template) for i in range(LIMIT)}
        board["shelters"] = {f"S{i}": {**board["shelters"]["A"], "offerId": f"offer-{i}"} for i in range(LIMIT)}
        result = solve(board, REFERENCE_TIME)[0]
        self.assertEqual(result["groupsProposed"], LIMIT)
        self.assertEqual(result["unknownDistanceCount"], LIMIT)
        board["groups"]["overflow"] = template
        with self.assertRaises(PlanningLimit):
            solve(board, REFERENCE_TIME)

    def test_seeded_cases_against_independent_exhaustive_oracle(self):
        rng = random.Random(4317)
        for case_index in range(20):
            groups = list("abcd")[:rng.randint(1, 4)]
            sites = list("ABC")[:rng.randint(1, 3)]
            sizes = {group: rng.randint(1, 4) for group in groups}
            room = {site: rng.randint(1, 6) for site in sites}
            eligible = {group: {site: rng.choice([100, 200, 300, None]) for site in reversed(sites)
                                if rng.randrange(4)} for group in groups}
            candidates = []
            for options in product([None, *sites], repeat=len(groups)):
                used = dict.fromkeys(sites, 0)
                assigned = {group: site for group, site in zip(groups, options) if site is not None}
                if any(site not in eligible[group] for group, site in assigned.items()):
                    continue
                for group, site in assigned.items():
                    used[site] += sizes[group]
                if any(used[site] > room[site] for site in sites):
                    continue
                distances = [eligible[group][site] for group, site in assigned.items()]
                score = (-sum(used.values()), -len(assigned), distances.count(None),
                         sum(item or 0 for item in distances), tuple(site is None for site in options),
                         tuple(site or "" for site in options))
                candidates.append((score, assigned))
            with self.subTest(case=case_index):
                self.assertEqual(exact(groups, sizes, eligible, room), min(candidates, key=lambda row: row[0])[1])


if __name__ == "__main__":
    unittest.main()
