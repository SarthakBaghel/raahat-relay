"""Phase 1 API for reading a synthetic shelter board."""
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import logging
import os
import re

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

BOARD_PATH = re.compile(r"/v1/runs/([A-Za-z0-9_-]{1,64})/board")
GRANT_HEADER = re.compile(r"Bearer ([A-Za-z0-9_-]{32,128})", re.IGNORECASE)

GROUP_FIELDS = ("requirement", "landmarkId", "createdAt", "status")
SHELTER_FIELDS = ("category", "landmarkId", "offerStatus", "confirmedAt", "validUntil")
REFERRAL_FIELDS = ("referralId", "shelterId", "holdUntil")


@lru_cache
def relay_table():
    import boto3

    return boto3.resource("dynamodb").Table(os.environ["RELAY_TABLE"])


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Expected a timestamp with a timezone")
    return parsed.astimezone(timezone.utc)


def active(item, now):
    try:
        return item is not None and timestamp(item["expiresAt"]) > now
    except (KeyError, TypeError, ValueError):
        return False


def pick(item, fields):
    return {name: item[name] for name in fields if name in item}


def visible_board(board, grant):
    role = grant["role"]
    if role == "VOLUNTEER":
        groups = {
            group_id: group
            for group_id, group in board["groups"].items()
            if group["creatorId"] == grant["actorId"]
        }
        shelter_ids = {
            group["referral"]["shelterId"]
            for group in groups.values()
            if group.get("referral") and group["status"] in {"ACCEPTED", "IN_TRANSIT", "ARRIVED"}
        }
    elif role == "CARETAKER":
        shelter_ids = {grant["allowedShelterId"]}
        groups = {
            group_id: group
            for group_id, group in board["groups"].items()
            if (group.get("referral") or {}).get("shelterId") in shelter_ids
        }
    else:
        groups = board["groups"]
        shelter_ids = board["shelters"].keys()

    visible_groups = {}
    for group_id, group in groups.items():
        visible_groups[group_id] = {"size": int(group["size"]), **pick(group, GROUP_FIELDS)}
        if group.get("referral") and (
            role != "VOLUNTEER" or group["status"] in {"ACCEPTED", "IN_TRANSIT", "ARRIVED"}
        ):
            visible_groups[group_id]["referral"] = pick(group["referral"], REFERRAL_FIELDS)
    return {
        "version": int(board["version"]),
        "mode": board["mode"],
        "role": role,
        "groups": visible_groups,
        "shelters": {
            shelter_id: pick(shelter, SHELTER_FIELDS)
            for shelter_id, shelter in board["shelters"].items()
            if shelter_id in shelter_ids
        },
    }


def handle(event, get_item, now):
    request_context = event.get("requestContext") or {}
    request_id = request_context.get("requestId", "local")
    headers = {key.lower(): value for key, value in (event.get("headers") or {}).items()}

    def respond(status, payload, operation):
        logger.info(json.dumps({
            "requestId": request_id, "status": status, "operation": operation,
        }))
        return {
            "statusCode": status,
            "headers": {
                "content-type": "application/json; charset=utf-8",
                "cache-control": "no-store",
                "x-request-id": request_id,
            },
            "body": json.dumps(payload),
        }

    def error(status, code, message, operation="board"):
        return respond(status, {"code": code, "message": message, "requestId": request_id}, operation)

    method = request_context.get("http", {}).get("method")
    path = event.get("rawPath", "")
    if method == "GET" and path == "/v1/health":
        return respond(200, {"status": "ok", "revision": os.getenv("BUILD_REVISION", "local")}, "health")

    match = BOARD_PATH.fullmatch(path)
    if method != "GET" or not match:
        return error(404, "NOT_FOUND", "This endpoint does not exist.", "route")
    run_id = match[1]
    credential = GRANT_HEADER.fullmatch(headers.get("authorization", ""))
    if not credential:
        return error(401, "AUTH_REQUIRED", "Open a current trial invitation.")
    digest = hashlib.sha256(credential[1].encode("ascii")).hexdigest()
    grant = get_item(f"AUTH#{digest}", "GRANT")
    if not active(grant, now) or grant.get("revoked", False):
        return error(401, "AUTH_INVALID", "This invitation is invalid or expired.")
    if grant["runId"] != run_id:
        return error(403, "RUN_FORBIDDEN", "This invitation belongs to another run.")
    if grant["role"] not in {"VOLUNTEER", "COORDINATOR", "CARETAKER"}:
        return error(403, "ROLE_FORBIDDEN", "This invitation does not allow board access.")
    if grant["role"] == "CARETAKER" and not grant.get("allowedShelterId"):
        return error(403, "ROLE_FORBIDDEN", "This invitation has no assigned site.")
    board = get_item(f"RUN#{run_id}", "STATE")
    if not active(board, now):
        return error(404, "RUN_UNAVAILABLE", "This trial is unavailable.")
    payload = visible_board(board, grant)
    payload.update(runId=run_id, serverTime=now.isoformat(), requestId=request_id)
    return respond(200, payload, "board")


def lambda_handler(event, context):
    def get_item(partition, sort):
        return relay_table().get_item(
            Key={"PK": partition, "SK": sort}, ConsistentRead=True,
        ).get("Item")

    return handle(event, get_item, datetime.now(timezone.utc))
