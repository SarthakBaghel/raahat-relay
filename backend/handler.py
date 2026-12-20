"""Raahat Relay routes for plans, groups, offers and expiry reconciliation."""
import base64
import binascii
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
import hashlib
import json
import logging
import os
import re

if __package__:
    from . import commands, deadlines, handoff, history, reservation, source_data, store
else:
    import commands
    import deadlines
    import handoff
    import history
    import reservation
    import source_data
    import store


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

IDENTIFIER = r"[A-Za-z0-9_-]{1,64}"
RUN_PATH = re.compile(rf"/v1/runs/({IDENTIFIER})/(board|plan|plans/approve|groups|reconcile|events|shelters/({IDENTIFIER})/offer|groups/({IDENTIFIER})/actions)")
COMMAND_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}")
PREVIEW_FINGERPRINT = re.compile(r"[a-f0-9]{64}")
ROUTES = {
    "board": ("GET", "board"), "plan": ("GET", "plan"), "plans/approve": ("POST", "approve"),
    "groups": ("POST", "group"), "reconcile": ("POST", "reconcile"), "events": ("GET", "events"),
}
WRITE_FIELDS = {
    "approve": {"fingerprint"}, "group": {"size", "requirement", "landmarkId"},
    "offer": {"offeredTotal", "category"}, "reconcile": set(), "action": {"action"},
}
GRANT_HEADER = re.compile(r"Bearer ([A-Za-z0-9_-]{32,128})", re.IGNORECASE)

GROUP_FIELDS = ("requirement", "landmarkId", "createdAt", "status")
SHELTER_FIELDS = ("category", "landmarkId", "offerStatus", "confirmedAt", "validUntil")
REFERRAL_FIELDS = ("referralId", "shelterId", "holdUntil", "acceptedAt", "departedAt", "arrivedAt", "reason")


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
    raw_board = board
    board, due = deadlines.effective_board(board, now)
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
        if group_id in due:
            visible_groups[group_id]["expiryCleanupPending"] = True
        if group["status"] == "REVIEW" and group.get("referral"):
            visible_groups[group_id]["reviewReason"] = group["referral"].get("reason")
        if group.get("referral") and (
            role != "VOLUNTEER" or group["status"] in {"ACCEPTED", "IN_TRANSIT", "ARRIVED"}
        ):
            visible_groups[group_id]["referral"] = pick(group["referral"], REFERRAL_FIELDS)
            if role == "VOLUNTEER" and group["status"] == "IN_TRANSIT":
                site = board["shelters"].get(group["referral"]["shelterId"], {})
                visible_groups[group_id]["travelLandmark"] = site.get("landmarkId")
    if role == "CARETAKER":
        visible_due = [
            group_id for group_id in due if raw_board["groups"][group_id]["referral"]["shelterId"] in shelter_ids
        ]
    else:
        visible_due = [group_id for group_id in due if group_id in groups]
    return {
        "version": int(board["version"]), "expiryCleanupPending": bool(visible_due),
        "mode": board["mode"],
        "role": role,
        "groups": visible_groups,
        "requestLandmarks": sorted(
            set(board.get("landmarkPoints", {})) | {
                group["landmarkId"] for group in groups.values() if group.get("landmarkId")
            }
        ) if role != "CARETAKER" else [],
        "permittedActions": {
            group_id: handoff.permitted_actions(board, grant, group, now)
            for group_id, group in groups.items()
        },
        "shelters": {
            shelter_id: {
                **pick(shelter, SHELTER_FIELDS if role != "VOLUNTEER" else ("category", "validUntil")),
                **({
                    **handoff.capacity_detail(board, shelter_id, now),
                    "freshness": deadlines.deadline_label(shelter, now), "offerId": shelter.get("offerId"),
                } if role != "VOLUNTEER" else {}),
            }
            for shelter_id, shelter in board["shelters"].items()
            if shelter_id in shelter_ids
        },
    }


def command_body(event, operation):
    raw = event.get("body") or ""
    if len(raw) > 4096:
        raise ValueError("Request body is too large.")
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw, validate=True)
    body = json.loads(raw)
    required = {"expectedVersion"} | WRITE_FIELDS[operation]
    optional = {"offerId"} if operation == "offer" else {"referralId", "reason"} if operation == "action" else set()
    withdrawing = operation == "offer" and isinstance(body, dict) and body.get("action") == "withdraw"
    if withdrawing:
        required = {"expectedVersion", "action", "offerId", "reason"}
        optional = set()
    if not isinstance(body, dict) or not required <= body.keys() or not body.keys() <= required | optional:
        raise ValueError("Supply only the expected fields for this command.")
    if type(body["expectedVersion"]) is not int or body["expectedVersion"] < 0:
        raise ValueError("Supply a nonnegative expectedVersion.")
    if operation == "approve" and (
        not isinstance(body["fingerprint"], str) or not PREVIEW_FINGERPRINT.fullmatch(body["fingerprint"])
    ):
        raise ValueError("Supply the preview fingerprint.")
    if operation == "group" and not (
        type(body["size"]) is int and 1 <= body["size"] <= 10
        and body["requirement"] in ("FAMILY", "GENERAL")
        and isinstance(body["landmarkId"], str) and re.fullmatch(IDENTIFIER, body["landmarkId"])
    ):
        raise commands.Error(422, "INVALID_GROUP", "Choose a landmark identifier, category and group size from 1 to 10.")
    if operation == "offer":
        observed = body.get("offerId")
        valid_id = isinstance(observed, str) and re.fullmatch(IDENTIFIER, observed)
        if withdrawing:
            if not valid_id or body["reason"] not in handoff.WITHDRAW_REASONS:
                raise commands.Error(422, "INVALID_WITHDRAWAL", "Supply the current offer ID and a withdrawal reason.")
        elif not (
            type(body["offeredTotal"]) is int and 0 <= body["offeredTotal"] < 10**38
            and body["category"] in ("FAMILY", "GENERAL") and (observed is None or valid_id)
        ):
            raise commands.Error(422, "INVALID_OFFER", "Supply a valid offer total, category and observed offer ID.")
    if operation == "action":
        action = body["action"]
        if not isinstance(action, str) or action not in handoff.ACTIONS:
            raise commands.Error(422, "INVALID_ACTION", "Supply a supported referral action.")
        referral_id = body.get("referralId")
        if referral_id is not None and (
            not isinstance(referral_id, str) or not re.fullmatch(IDENTIFIER, referral_id)
        ):
            raise commands.Error(422, "INVALID_REFERRAL", "Supply the current referral ID.")
        if referral_id is None and action != "cancel":
            raise commands.Error(422, "INVALID_REFERRAL", "Supply the current referral ID.")
        if action == "refuse_arrival":
            if body.get("reason") not in handoff.REFUSAL_REASONS:
                raise commands.Error(422, "INVALID_REASON", "Choose a supported refusal reason.")
        elif "reason" in body:
            raise commands.Error(422, "INVALID_REASON", "Only refusal requires a reason on this route.")
    return body


def json_number(value):
    if isinstance(value, Decimal) and value == value.to_integral_value():
        return int(value)
    raise TypeError(f"Unexpected JSON value type {type(value).__name__}")


def handle(event, get_item, now, commit=None, clock=None, event_reader=None, source_reader=None):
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
            "body": json.dumps(payload, default=json_number),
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
    if not match:
        return error(404, "NOT_FOUND", "This endpoint does not exist.")
    run_id, route, site_id, group_id = match.groups()
    if site_id:
        expected_method, route_operation = "PUT", "offer"
    elif group_id:
        expected_method, route_operation = "POST", "action"
    else:
        expected_method, route_operation = ROUTES[route]
    if method != expected_method:
        return error(404, "NOT_FOUND", "This endpoint does not exist.")
    operation = route_operation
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
    role = grant.get("role")
    if (not grant.get("actorId") or role not in {"VOLUNTEER", "COORDINATOR", "CARETAKER"}
            or (role == "CARETAKER" and not grant.get("allowedShelterId"))
            or (role != "CARETAKER" and "allowedShelterId" in grant)):
        return error(403, "ROLE_FORBIDDEN", "This invitation cannot access this board.")
    if operation in WRITE_FIELDS:
        key = headers.get("idempotency-key", "")
        try:
            if operation != "action":
                commands.authorize(grant, run_id, operation, now, site_id)
            if not COMMAND_KEY.fullmatch(key):
                return error(400, "INVALID_KEY", "Supply a valid Idempotency-Key.")
            try:
                body = command_body(event, operation)
            except (ValueError, UnicodeError, binascii.Error):
                code = "INVALID_APPROVAL" if operation == "approve" else "INVALID_COMMAND"
                return error(400, code, "Supply valid JSON with the expected command fields.")
            return respond(200, commands.mutate(
                run_id, request_id, auth_key, key, operation, body, get_item, commit, clock, site_id, group_id,
            ))
        except commands.Error as failure:
            return error(failure.status, failure.code, str(failure), failure.version)
        except reservation.PlanningLimit as failure:
            return error(409, "PLANNING_LIMIT", str(failure))
        except reservation.TransactionUnknown:
            return error(503, "OUTCOME_UNKNOWN", "Retry this request with its original key and body.")

    if operation in {"plan", "events"} and role != "COORDINATOR":
        return error(403, "ROLE_FORBIDDEN", "Only a coordinator can access this resource.")
    board = get_item(f"RUN#{run_id}", "STATE")
    now = clock()
    if not reservation.active(grant, now):
        return error(401, "AUTH_INVALID", "This invitation is invalid or expired.")
    if not reservation.active(board, now):
        return error(404, "RUN_UNAVAILABLE", "This trial is unavailable.")
    if role == "CARETAKER" and grant["allowedShelterId"] not in board["shelters"]:
        return error(403, "ROLE_FORBIDDEN", "This invitation cannot access this board.")
    if route == "plan":
        try:
            payload = reservation.preview(run_id, board, now)
        except reservation.PlanningLimit as failure:
            return error(409, "PLANNING_LIMIT", str(failure), int(board["version"]))
    elif operation == "events":
        try:
            page = history.page_parameters(event.get("queryStringParameters"), int(board["version"]))
        except (TypeError, ValueError):
            return error(400, "INVALID_HISTORY_PAGE", "Supply a valid history limit and version range.")
        payload = history.event_page(event_reader(run_id), *page)
    else:
        payload = visible_board(board, grant, now)
        if role == "COORDINATOR" and source_reader:
            payload["directory"] = source_reader()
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

    return handle(event, get_item, clock(), commit=commit, clock=clock,
                  event_reader=lambda run_id: history.query_events(relay_table(), run_id),
                  source_reader=source_data.directory_context)


@lru_cache
def transaction_client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "dynamodb", config=Config(retries={"total_max_attempts": 1}, connect_timeout=2, read_timeout=2),
    )
