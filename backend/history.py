"""Coordinator-only projection of one run's ordered event ledger."""


CHANGE_FIELDS = (
    "groupId", "shelterId", "offerId", "referralId", "previousOfferId", "priorStatus", "nextStatus",
    "reason", "offeredTotal", "committedPlaces", "usablePlaces", "shortfallPlaces", "offerStatus",
    "reviewReason", "withdrawalReason",
)


def page_parameters(parameters, current):
    parameters = parameters or {}
    if set(parameters) - {"limit", "afterVersion", "throughVersion"}:
        raise ValueError("Unsupported history query")
    limit = int(parameters.get("limit", 20))
    after = int(parameters.get("afterVersion", 0))
    through = int(parameters.get("throughVersion", current))
    if not 1 <= limit <= 50 or not 0 <= after <= through <= current:
        raise ValueError("Invalid history page")
    return limit, after, through


def event_page(rows, limit, after, through):
    ordered = sorted(
        (row for row in rows if after < int(row["resultingVersion"]) <= through),
        key=lambda row: int(row["resultingVersion"]),
    )
    page = [
        {
            "version": int(row["resultingVersion"]), "requestId": row["requestId"], "role": row["role"],
            "operation": row["operation"], "occurredAt": row["occurredAt"], "resultCode": row["resultCode"],
            "changes": [{name: item[name] for name in CHANGE_FIELDS if name in item}
                        for item in row["changes"]],
        }
        for row in ordered[:limit]
    ]
    return {
        "events": page, "throughVersion": through,
        "nextAfterVersion": page[-1]["version"] if len(ordered) > limit else None,
    }


def query_events(table, run_id):
    projected = ("requestId", "role", "operation", "occurredAt", "resultCode", "resultingVersion", "changes")
    names = {f"#f{i}": field for i, field in enumerate(projected)}
    args = {
        "KeyConditionExpression": "PK = :pk AND begins_with(SK, :prefix)",
        "ExpressionAttributeValues": {":pk": f"RUN#{run_id}", ":prefix": "EVT#"},
        "ProjectionExpression": ", ".join(names),
        "ExpressionAttributeNames": names,
        "ConsistentRead": True,
    }
    while True:
        response = table.query(**args)
        yield from response["Items"]
        cursor = response.get("LastEvaluatedKey")
        if not cursor:
            break
        args["ExclusiveStartKey"] = cursor
