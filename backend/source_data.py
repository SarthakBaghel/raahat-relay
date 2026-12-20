"""Load the pinned public-directory context from the private snapshot bucket."""
from functools import lru_cache
import json
import logging
import os


@lru_cache(maxsize=1)
def read_version(bucket, key, version):
    import boto3

    response = boto3.client("s3").get_object(Bucket=bucket, Key=key, VersionId=version)
    with response["Body"] as stream:
        document = json.loads(stream.read(128_000))
    return directory_view(document)


def directory_view(document):
    """Project only reviewed context. A directory row cannot advertise live space."""
    if document["classification"] != "PUBLIC_DIRECTORY_CONTEXT":
        raise ValueError("Unexpected directory snapshot")
    records = []
    for row in document["shelters"]:
        record = {field: row[field] for field in (
            "directoryCode", "label", "publishedPurpose", "listedCapacity", "revisedCapacity",
        )}
        record["observation"] = {field: row["observation"][field] for field in ("date", "shift", "occupancy")}
        record["currentAvailability"] = "UNKNOWN"
        record["categoryRestriction"] = row.get("categoryRestriction")
        records.append(record)
    sources = document["sources"]
    return {
        "snapshotId": document["snapshotId"], "shelters": records,
        "synthetic": document.get("synthetic") is True,
        "directoryUrl": sources["directory"]["url"],
        "occupancyUrl": sources["occupancy"]["url"],
        "directoryRetrievedAt": sources["directory"].get("retrievedAt"),
        "occupancyRetrievedAt": sources["occupancy"].get("retrievedAt"),
    }


def directory_context():
    bucket = os.getenv("DIRECTORY_BUCKET")
    key = os.getenv("DIRECTORY_KEY")
    version = os.getenv("DIRECTORY_VERSION")
    if not all((bucket, key, version)):
        return None
    try:
        return read_version(bucket, key, version)
    except Exception as error:
        logging.getLogger(__name__).warning("Directory snapshot unavailable (%s)", type(error).__name__)
        return None
