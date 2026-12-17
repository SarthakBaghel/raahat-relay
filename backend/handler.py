"""Raahat Relay API for reading a board and approving a preview."""
import base64
import binascii
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import logging
import os
import re

if __package__:
    from . import reservation, store
else:
    import reservation
    import store


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

RUN_PATH = re.compile(r"/v1/runs/([A-Za-z0-9_-]{1,64})/(board|plan|plans/approve)")
COMMAND_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}")
PREVIEW_FINGERPRINT = re.compile(r"[a-f0-9]{64}")
ROUTE_METHOD = {"board": "GET", "plan": "GET", "plans/approve": "POST"}
GRANT_HEADER = re.compile(r"Bearer ([A-Za-z0-9_-]{32,128})", re.IGNORECASE)

GROUP_FIELDS = ("requirement", "landmarkId", "createdAt", "status")
SHELTER_FIELDS = ("category", "landmarkId", "offerStatus", "confirmedAt", "validUntil")
REFERRAL_FIELDS = ("referralId", "shelterId", "holdUntil")


@lru_cache
def relay_table():
    import boto3
    from botocore.config import Config

    # The app owns write retries so each explicit attempt rechecks deadlines.
    return boto3.resource(
        "dynamodb", config=Config(retries={"total_max_attempts": 1}, connect_timeout=2, read_timeout=2),
    ).Table(os.environ["RELAY_TABLE"])


def pick(item, fields):
    return {name: item[name] for name in fields if name in item}


def visible_board(board, grant, now):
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
            shelter_id: {
                **pick(shelter, SHELTER_FIELDS),
                **(reservation.shelter_capacity(board, shelter_id, now) if role != "VOLUNTEER" else {}),
            }
            for shelter_id, shelter in board["shelters"].items()
            if shelter_id in shelter_ids
        },
    }


def approval_body(event):
    raw = event.get("body") or ""
    if len(raw) > 4096:
        raise ValueError("Approval body is too large")
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw, validate=True)
    body = json.loads(raw)
    if (
        not isinstance(body, dict) or set(body) != {"expectedVersion", "fingerprint"}
        or type(body["expectedVersion"]) is not int or body["expectedVersion"] < 0
        or not isinstance(body["fingerprint"], str)
        or not PREVIEW_FINGERPRINT.fullmatch(body["fingerprint"])
    ):
        raise ValueError("Invalid approval inputs")
    return body


def handle(event, get_item, now, commit=None, clock=None):
    clock = clock or (lambda: now)
    request_context = event.get("requestContext") or {}
    request_id = request_context.get("requestId", "local")
    headers = {key.lower(): value for key, value in (event.get("headers") or {}).items()}
    operation = "route"
    run_id = None

    def respond(status, payload):
        diagnostic = {"requestId": request_id, "status": status, "operation": operation}
        if run_id:
            diagnostic["runId"] = run_id
        for name in ("code", "currentVersion", "resultingVersion", "replayed", "originalRequestId"):
            if name in payload:
                diagnostic[name] = payload[name]
        if operation == "approve" and status == 200:
            diagnostic["holds"] = len(payload["outcome"]["holds"])
        logger.info(json.dumps(diagnostic))
        return {
            "statusCode": status,
            "headers": {
                "content-type": "application/json; charset=utf-8",
                "cache-control": "no-store",
                "x-request-id": request_id,
            },
            "body": json.dumps(payload),
        }

    def error(status, code, message, version=None):
        payload = {"code": code, "message": message, "requestId": request_id}
        if version is not None:
            payload["currentVersion"] = version
        return respond(status, payload)

    method = request_context.get("http", {}).get("method")
    path = event.get("rawPath", "")
    if method == "GET" and path == "/v1/health":
        operation = "health"
        return respond(200, {"status": "ok", "revision": os.getenv("BUILD_REVISION", "local")})

    match = RUN_PATH.fullmatch(path)
    if not match or method != ROUTE_METHOD[match[2]]:
        return error(404, "NOT_FOUND", "This endpoint does not exist.")
    run_id, route = match.groups()
    operation = "approve" if route == "plans/approve" else route
    credential = GRANT_HEADER.fullmatch(headers.get("authorization", ""))
    if not credential:
        return error(401, "AUTH_REQUIRED", "Open a current trial invitation.")
    digest = hashlib.sha256(credential[1].encode("ascii")).hexdigest()
    auth_key = f"AUTH#{digest}"
    grant = get_item(auth_key, "GRANT")
    now = clock()
    if not reservation.active(grant, now) or grant.get("revoked", False):
        return error(401, "AUTH_INVALID", "This invitation is invalid or expired.")
    if grant["runId"] != run_id:
        return error(403, "RUN_FORBIDDEN", "This invitation belongs to another run.")
    role = grant["role"]
    if role not in {"VOLUNTEER", "COORDINATOR", "CARETAKER"} or (
        role == "CARETAKER" and not grant.get("allowedShelterId")
    ):
        return error(403, "ROLE_FORBIDDEN", "This invitation cannot access this board.")
    if route != "board" and (role != "COORDINATOR" or "allowedShelterId" in grant):
        return error(403, "ROLE_FORBIDDEN", "Only a coordinator can access this plan.")

    if route == "plans/approve":
        key = headers.get("idempotency-key", "")
        if not COMMAND_KEY.fullmatch(key):
            return error(400, "INVALID_KEY", "Supply a valid Idempotency-Key.")
        try:
            body = approval_body(event)
        except (ValueError, UnicodeError, binascii.Error):
            return error(400, "INVALID_APPROVAL", "Supply expectedVersion and the preview fingerprint.")
        try:
            return respond(200, reservation.approve(
                run_id, request_id, auth_key, key, body, get_item, commit, clock,
            ))
        except reservation.ApprovalError as failure:
            return error(failure.status, failure.code, str(failure), failure.version)
        except reservation.PlanningLimit as failure:
            return error(409, "PLANNING_LIMIT", str(failure))
        except reservation.TransactionUnknown:
            return error(503, "OUTCOME_UNKNOWN", "Retry this request with its original key and body.")

    board = get_item(f"RUN#{run_id}", "STATE")
    now = clock()
    if not reservation.active(board, now):
        return error(404, "RUN_UNAVAILABLE", "This trial is unavailable.")
    if route == "plan":
        try:
            payload = reservation.preview(run_id, board, now)
        except reservation.PlanningLimit as failure:
            return error(409, "PLANNING_LIMIT", str(failure), int(board["version"]))
    else:
        payload = visible_board(board, grant, now)
    payload.update(runId=run_id, serverTime=now.isoformat(), requestId=request_id)
    return respond(200, payload)


def lambda_handler(event, context):
    def get_item(partition, sort):
        return relay_table().get_item(
            Key={"PK": partition, "SK": sort}, ConsistentRead=True,
        ).get("Item")

    def commit(*args):
        table = relay_table()
        # Resource clients automatically serialize Table.put_item. The transaction
        # adapter serializes explicitly, so use a low-level client without those hooks.
        store.transact(table.name, transaction_client(), *args)

    def clock():
        return datetime.now(timezone.utc)

    return handle(event, get_item, clock(), commit=commit, clock=clock)


@lru_cache
def transaction_client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "dynamodb", config=Config(retries={"total_max_attempts": 1}, connect_timeout=2, read_timeout=2),
    )
