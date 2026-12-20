from datetime import date
import json
from pathlib import Path
import unittest

from backend.source_data import directory_view
from scripts.prepare_shelter_snapshot import build_snapshot


DIRECTORY_HEADER = [
    "Sl. No.", "NS Code", "Distt. Name", "Night Shelter Name", "Type", "Capacity",
    "Revised Capacity", "Area(Sq.Ft.)", "Division", "Cluster", "Purpose",
]
SITES = [
    ("99", "099", "Jama Masjid-1", "Women", "24"),
    ("101", "101", "Jama Masjid (ii) Male", "General", "30"),
    ("113", "113", "Jama Masjid (iii) Family", "Families", "26"),
    ("114", "114", "Jama Masjid-IV", "Families", "15"),
    ("209", "209", "Jama Masjid-5", "Families", "0"),
    ("540", "540", "Jama Masjid Meena Bazar 1", "Families", "NA"),
]


def table(rows):
    return ("<table>" + "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows
    ) + "</table>").encode()


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.directory = [DIRECTORY_HEADER] + [
            ["", code, "Central", name, "Tent", "50", "20", "500", "Div", "Cluster", purpose]
            for code, _, name, purpose, _ in SITES
        ]
        self.occupancy = [
            ["", "NS Code", "Night Shelter", "Capacity", "Agency", "15/12/2026", "16/12/2026", "Average"],
            ["Day", "Night", "Day", "Night", "Day", "Night"],
        ] + [
            ["", code, name, "50", "excluded agency field", "28", "29", "25", count, "0", "0"]
            for _, code, name, _, count in SITES
        ]

    def build(self, day=16):
        return build_snapshot(
            table(self.directory), table(self.occupancy), date(2026, 12, day),
            "2026-12-17T17:18:41Z", "2026-12-17T17:18:47Z",
        )

    def test_dates_codes_zero_and_unknown_are_preserved(self):
        by_code = {site["directoryCode"]: site for site in self.build()["shelters"]}
        self.assertEqual(len(by_code), 6)
        self.assertEqual(by_code["99"]["occupancyCode"], "099")
        self.assertEqual(by_code["113"]["observation"], {"date": "2026-12-16", "shift": "NIGHT", "occupancy": 26})
        self.assertEqual(by_code["113"]["listedCapacity"], 50)
        self.assertEqual(by_code["113"]["revisedCapacity"], 20)
        self.assertEqual(by_code["209"]["observation"]["occupancy"], 0)
        self.assertIsNone(by_code["540"]["observation"]["occupancy"])
        self.assertIsNone(by_code["101"]["category"])
        self.assertIsNone(by_code["99"]["category"])
        self.assertTrue(all(site["currentAvailability"] == "UNKNOWN" for site in by_code.values()))
        self.assertNotIn("excluded agency field", str(self.build()))

    def test_duplicate_normalized_code_rejected(self):
        self.occupancy.append([*self.occupancy[2]])
        self.occupancy[-1][1] = "99"
        with self.assertRaisesRegex(ValueError, "Ambiguous occupancy join for shelter 99"):
            self.build()

    def test_directory_view_keeps_provenance_and_excludes_unreviewed_fields(self):
        snapshot = self.build()
        first = snapshot["shelters"][0]
        first.update(offeredTotal=12, currentAvailability="AVAILABLE")
        first["observation"]["contact"] = "excluded"
        view = directory_view(snapshot)
        self.assertEqual(view["directoryRetrievedAt"], "2026-12-17T17:18:41Z")
        self.assertEqual(view["occupancyRetrievedAt"], "2026-12-17T17:18:47Z")
        self.assertFalse(view["synthetic"])
        record = view["shelters"][0]
        self.assertEqual(record["categoryRestriction"], first["categoryRestriction"])
        self.assertEqual(record["currentAvailability"], "UNKNOWN")
        self.assertNotIn("offeredTotal", record)
        self.assertNotIn("contact", record["observation"])
        self.assertEqual(view["shelters"][4]["observation"]["occupancy"], 0)
        self.assertIsNone(view["shelters"][5]["observation"]["occupancy"])

    def test_fictional_example_is_identified_without_inventing_retrieval_times(self):
        path = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic-directory-snapshot.json"
        view = directory_view(json.loads(path.read_text()))
        self.assertTrue(view["synthetic"])
        self.assertIsNone(view["directoryRetrievedAt"])
        self.assertIsNone(view["occupancyRetrievedAt"])

    def test_category_drift_requires_review(self):
        self.directory[3][-1] = "General"
        with self.assertRaisesRegex(ValueError, "Recheck the category"):
            self.build()

    def test_missing_date_and_wrong_shift_headers_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "observation date missing"):
            self.build(day=14)
        self.occupancy[1][3] = "Day"
        with self.assertRaisesRegex(ValueError, "one night slot"):
            self.build()


if __name__ == "__main__":
    unittest.main()
