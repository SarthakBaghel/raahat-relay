"""Build a reviewed DUSIB snapshot from two saved source pages."""
import argparse
from datetime import date, datetime
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re


DIRECTORY_URL = "https://delhishelterboard.in/occupancy-report/index-ag2.php"
OCCUPANCY_URL = "https://delhishelterboard.in/occupancy-report/index-dt.php"
LOCATION_URL = "https://en.wikipedia.org/wiki/Jama_Masjid,_Delhi"
# These are the six rows reviewed for this snapshot. A changed category requires
# another review, so a feed change cannot silently alter planner eligibility.
REVIEWED_PURPOSES = {
    "99": "Women", "101": "General", "113": "Families",
    "114": "Families", "209": "Families", "540": "Families",
}
LANDMARK = {"label": "Jama Masjid neighbourhood", "latitude": 28.651, "longitude": 77.233,
            "precision": "neighbourhood", "sourceUrl": LOCATION_URL}


class TableRows(HTMLParser):
    """Read the text cells of each source table in page order."""

    def __init__(self, raw):
        super().__init__()
        self.rows = []
        self.row = self.cell = None
        self.feed(raw.decode("utf-8-sig"))
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in {"th", "td"} and self.row is not None:
            self.cell = []

    def handle_data(self, value):
        if self.cell is not None:
            self.cell.append(value)

    def handle_endtag(self, tag):
        if tag in {"th", "td"} and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = self.cell = None


def normalise_code(value):
    return str(int(value)) if re.fullmatch(r"[0-9]+", value) else None


def reported_count(value):
    if value.upper() in {"", "NA", "N/A", "-", "—"}:
        return None
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError(f"Unrecognized count {value!r}")
    return int(value)


def select_rows(rows, source):
    index = {}
    for row in rows:
        code = normalise_code(row[1]) if len(row) > 1 else None
        if code not in REVIEWED_PURPOSES:
            continue
        if code in index:
            raise ValueError(f"Ambiguous {source} join for shelter {code}")
        index[code] = row
    if missing := REVIEWED_PURPOSES.keys() - index.keys():
        raise ValueError(f"Missing {source} rows: {', '.join(sorted(missing))}")
    return index


def normalise_label(value):
    return " ".join(re.findall(r"\w+", value.casefold()))


def occupancy_column(rows, observation_date, shift):
    headers = [i for i, row in enumerate(rows) if row[1:4] == ["NS Code", "Night Shelter", "Capacity"]]
    if len(headers) != 1 or headers[0] + 1 >= len(rows):
        raise ValueError("Expected one dated report header with a shift row")
    row_index = headers[0]
    header = rows[row_index]
    shifts = rows[row_index + 1]
    displayed_date = observation_date.strftime("%d/%m/%Y")
    dates = header[5:]
    if dates.count(displayed_date) != 1 or len(shifts) != len(dates) * 2:
        raise ValueError("Requested observation date missing or the shift header is ambiguous")
    offset = dates.index(displayed_date) * 2
    pair = [item.casefold() for item in shifts[offset:offset + 2]]
    if sorted(pair) != ["day", "night"]:
        raise ValueError("Expected one day slot and one night slot")
    return 5 + offset + pair.index(shift), 5 + len(shifts)


def source_metadata(raw, url, retrieved_at):
    instant = datetime.fromisoformat(retrieved_at)
    if instant.utcoffset() is None:
        raise ValueError("Retrieval timestamps need a time zone")
    return {"url": url, "retrievedAt": retrieved_at, "sha256": sha256(raw).hexdigest()}


def build_snapshot(directory, occupancy, observation_date, directory_time, occupancy_time):
    directory_rows = TableRows(directory).rows
    expected_header = [
        "Sl. No.", "NS Code", "Distt. Name", "Night Shelter Name", "Type",
        "Capacity", "Revised Capacity", "Area(Sq.Ft.)", "Division", "Cluster", "Purpose",
    ]
    if sum(row[:11] == expected_header for row in directory_rows) != 1:
        raise ValueError("Directory headings changed. Review the import before using it.")
    occupancy_rows = TableRows(occupancy).rows
    column, row_length = occupancy_column(occupancy_rows, observation_date, "night")
    directory_index = select_rows(directory_rows, "directory")
    occupancy_index = select_rows(occupancy_rows, "occupancy")
    sources = {
        "directory": source_metadata(directory, DIRECTORY_URL, directory_time),
        "occupancy": source_metadata(occupancy, OCCUPANCY_URL, occupancy_time),
    }
    shelters = []
    for code, reviewed_purpose in REVIEWED_PURPOSES.items():
        site = directory_index[code]
        report = occupancy_index[code]
        if len(site) < len(expected_header) or len(report) != row_length:
            raise ValueError(f"Unexpected column count for shelter {code}")
        if normalise_label(site[3]) != normalise_label(report[2]):
            raise ValueError(f"Directory and report names disagree for shelter {code}")
        if site[10] != reviewed_purpose or "jama masjid" not in normalise_label(site[3]):
            raise ValueError(f"Recheck the category or location for shelter {code}")
        category = "FAMILY" if reviewed_purpose == "Families" else None
        restriction = None
        if code == "99":
            restriction = "Women category is outside the prototype's automatic matching rules."
        if code == "101":
            restriction = "Purpose is General but the site label specifies Male. Treat as restricted pending review."
        shelters.append({
            "shelterId": f"dusib-{code}",
            "directoryCode": site[1],
            "occupancyCode": report[1],
            "label": site[3],
            "publishedPurpose": site[10],
            "category": category,
            "categoryRestriction": restriction,
            "approximatePoint": {key: LANDMARK[key] for key in ("latitude", "longitude", "precision")},
            "listedCapacity": reported_count(site[5]),
            "revisedCapacity": reported_count(site[6]),
            "occupancyReportListedCapacity": reported_count(report[3]),
            "observation": {
                "date": observation_date.isoformat(), "shift": "NIGHT", "occupancy": reported_count(report[column]),
            },
            "currentAvailability": "UNKNOWN",
        })
    snapshot = {
        "schemaVersion": 1, "classification": "PUBLIC_DIRECTORY_CONTEXT",
        "sources": sources, "locationAnchor": LANDMARK, "shelters": shelters,
    }
    digest = sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    snapshot["snapshotId"] = f"dusib-jama-masjid-{observation_date.isoformat()}-{digest[:12]}"
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--occupancy", type=Path, required=True)
    parser.add_argument("--directory-retrieved-at", required=True)
    parser.add_argument("--occupancy-retrieved-at", required=True)
    parser.add_argument("--observation-date", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        snapshot = build_snapshot(
            args.directory.read_bytes(), args.occupancy.read_bytes(), args.observation_date,
            args.directory_retrieved_at, args.occupancy_retrieved_at,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"Snapshot failed: {error}\n")
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n")
    print(f"{snapshot['snapshotId']} validated with {len(snapshot['shelters'])} reviewed sites")


if __name__ == "__main__":
    main()
