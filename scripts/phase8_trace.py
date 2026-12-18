"""Link the browser's arrival response to its AWS log and durable receipt."""
import argparse
import json
from pathlib import Path

from scripts.phase4_aws_smoke import Smoke, require
from scripts.reservation_races import ledger


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", required=True)
    parser.add_argument("--log-group", required=True)
    parser.add_argument("--profile", default="raahat-relay")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    local = json.loads(args.trace.read_text())
    request_id = local["arrivalRequestId"]
    smoke = Smoke(args)
    trace = smoke.trace({"requestId": request_id, "originalRequestId": request_id}, 200,
                        replayed=False, operation="action")
    state, events = ledger(smoke, local["run"])
    arrivals = [row for row in events if row["operation"]["S"] == "CONFIRM_ARRIVAL"]
    require(len(arrivals) == 1 and arrivals[0]["requestId"]["S"] == request_id,
            "The browser arrival does not match one durable receipt.")
    version = int(arrivals[0]["resultingVersion"]["N"])
    require(version == int(state["version"]["N"]) == 6 and len(events) == 6,
            "Unexpected arrival or final ledger version.")
    trace.update(receiptRequestAlias=smoke.alias(arrivals[0]["requestId"]["S"]),
                 resultingVersion=version, operation="CONFIRM_ARRIVAL", matchingReceipts=1)
    args.output.write_text(json.dumps(trace, indent=2) + "\n")
    print("Arrival response, CloudWatch log, and DynamoDB receipt matched.")


if __name__ == "__main__":
    main()
