import json
import unittest

from backend.handler import handle
from test_phase5 import PhaseFiveHarness


class PhaseSevenTests(PhaseFiveHarness, unittest.TestCase):
    def scoped_view(self, actor, reader):
        result = handle({
            "rawPath": "/v1/runs/trial/board",
            "headers": {"authorization": "Bearer " + self.tokens[actor]},
            "requestContext": {"http": {"method": "GET"}},
        }, self.read, self.now, source_reader=reader)
        return json.loads(result["body"])

    def test_directory_reader_only_invoked_for_coordinator(self):
        calls = []
        def source():
            calls.append(True)
            return {"snapshotId": "pinned"}
        self.assertNotIn("directory", self.scoped_view("volunteer", source))
        self.assertNotIn("directory", self.scoped_view("caretaker-a", source))
        self.assertEqual(self.scoped_view("coordinator", source)["directory"]["snapshotId"], "pinned")
        self.assertEqual(calls, [True])

    def test_volunteer_directions_only_projected_in_transit(self):
        group_id, _, _, _, _ = self.hold()
        group = self.board["groups"][group_id]
        self.board["shelters"]["A"]["landmarkId"] = "practice-marker"
        for status in ("HELD", "ACCEPTED", "IN_TRANSIT", "REVIEW", "ARRIVED"):
            group["status"] = status
            view = self.scoped_view("volunteer", lambda: None)
            self.assertEqual("travelLandmark" in view["groups"][group_id], status == "IN_TRANSIT")
            self.assertFalse(any("landmarkId" in shelter for shelter in view["shelters"].values()))
        self.assertEqual(view["requestLandmarks"], ["square"])


if __name__ == "__main__":
    unittest.main()
