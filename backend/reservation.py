"""Plan and approve the single-family Phase 2 reservation."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from uuid import uuid4


COMMITTED = {"HELD", "ACCEPTED", "IN_TRANSIT", "REVIEW", "ARRIVED"}
HOLD_DURATION = timedelta(minutes=5)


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


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return sha256(encoded).hexdigest()


def shelter_capacity(board, shelter_id, now):
    shelter = board["shelters"][shelter_id]
    total = shelter.get("offeredTotal")
    committed = sum(
        int(group["size"]) for group in board["groups"].values()
        if group["status"] in COMMITTED
        and (group.get("referral") or {}).get("shelterId") == shelter_id
    )
    valid_until = shelter.get("validUntil")
    current = (
        shelter.get("offerStatus") == "ACTIVE" and valid_until is not None
        and timestamp(valid_until) > now and not shelter.get("reviewReason")
    )
    return {
        "offeredTotal": int(total) if total is not None else None,
        "committedPlaces": committed,
        "usablePlaces": max(0, int(total) - committed) if current and total is not None else 0,
    }


def preview(run_id, board, now):
    """Compute one match. Phase 4 will replace selection with the full planner."""
    version = int(board["version"])
    assignments = []
    if len(board["groups"]) == 1 and len(board["shelters"]) == 1:
        group_id, group = next(iter(board["groups"].items()))
        shelter_id, shelter = next(iter(board["shelters"].items()))
        offer_id = shelter.get("offerId")
        size = int(group["size"])
        if (
            group["status"] == "OPEN" and group["requirement"] in {"FAMILY", "GENERAL"}
            and group["requirement"] == shelter["category"] and offer_id
            and offer_id not in group.get("declinedOfferIds", [])
            and 1 <= size <= shelter_capacity(board, shelter_id, now)["usablePlaces"]
        ):
            assignments.append({
                "groupId": group_id, "shelterId": shelter_id, "size": size,
                "offerId": offer_id, "validUntil": shelter["validUntil"],
            })
    return {
        "version": version, "assignments": assignments,
        "fingerprint": fingerprint({
            "runId": run_id, "version": version, "assignments": assignments,
            "policy": "single-match-v1",
        }),
        "validUntil": assignments[0]["validUntil"] if assignments else None,
    }


class ApprovalError(Exception):
    def __init__(self, status, code, message, version=None):
        super().__init__(message)
        self.status, self.code, self.version = status, code, version


class TransactionConflict(Exception):
    """A cancelled conditional or conflicting DynamoDB transaction."""


class TransactionUnknown(Exception):
    """The final result was unavailable. Recover using the original key."""


def approve(run_id, request_id, auth_key, command_key, body, read, commit, clock):
    partition = f"RUN#{run_id}"
    receipt_key = "EVT#" + fingerprint(command_key)
    for attempt in range(3):
        grant = read(auth_key, "GRANT")
        now = clock()
        if not active(grant, now) or grant.get("revoked", False):
            raise ApprovalError(401, "AUTH_INVALID", "This invitation is invalid or expired.")
        if grant["runId"] != run_id or grant["role"] != "COORDINATOR":
            raise ApprovalError(403, "ROLE_FORBIDDEN", "This invitation cannot approve this plan.")
        scope = {
            "actorId": grant["actorId"], "role": grant["role"],
            "allowedShelterId": grant.get("allowedShelterId"),
        }
        payload_hash = fingerprint({
            **scope, "runId": run_id, "method": "POST", "route": "plans/approve", "body": body,
        })
        # Locate the receipt before making a decision based on mutable board fields.
        event = read(partition, receipt_key)
        board = read(partition, "STATE")
        now = clock()
        if not active(grant, now):
            raise ApprovalError(401, "AUTH_INVALID", "This invitation is invalid or expired.")
        if not active(board, now):
            raise ApprovalError(404, "RUN_UNAVAILABLE", "This trial is unavailable.")
        version = int(board["version"])
        if event is not None:
            if any(event.get(name) != value for name, value in scope.items()):
                raise ApprovalError(403, "RECEIPT_FORBIDDEN", "This receipt belongs to another coordinator.")
            if event["payloadHash"] != payload_hash:
                raise ApprovalError(409, "KEY_REUSED", "Use the original request with this key.", version)
            return approval_response(run_id, request_id, event, True, now)

        if version != body["expectedVersion"]:
            raise ApprovalError(409, "STALE_VERSION", "The board changed. Refresh the plan.", version)
        plan = preview(run_id, board, now)
        if not plan["assignments"] or body["fingerprint"] != plan["fingerprint"]:
            raise ApprovalError(409, "PLAN_CHANGED", "No current matching preview. Refresh the plan.", version)
        if attempt == 2:
            raise TransactionUnknown
        assignment = plan["assignments"][0]
        now = clock()
        if not active(grant, now):
            raise ApprovalError(401, "AUTH_INVALID", "This invitation is invalid or expired.")
        if not active(board, now):
            raise ApprovalError(404, "RUN_UNAVAILABLE", "This trial is unavailable.")
        valid_until = timestamp(assignment["validUntil"])
        if now >= valid_until:
            raise ApprovalError(409, "PLAN_CHANGED", "The offer expired. Refresh the plan.", version)
        held_at = now.isoformat(timespec="microseconds")
        referral = {
            "referralId": uuid4().hex, "shelterId": assignment["shelterId"],
            "offerId": assignment["offerId"], "heldAt": held_at,
            "holdUntil": min(now + HOLD_DURATION, valid_until).isoformat(),
        }
        state = deepcopy(board)
        state.update(version=version + 1, updatedAt=held_at)
        state["groups"][assignment["groupId"]].update(status="HELD", referral=referral)
        change = {
            "groupId": assignment["groupId"], **referral, "size": assignment["size"],
            "priorStatus": "OPEN", "nextStatus": "HELD",
        }
        event = {
            "PK": partition, "SK": receipt_key, **scope, "requestId": request_id,
            "operation": "APPROVE_PLAN", "payloadHash": payload_hash,
            "resultingVersion": version + 1, "occurredAt": held_at,
            "changes": [change], "resultCode": "APPROVED",
            "responseSummary": {"holds": [change]}, "purgeAt": board["purgeAt"],
        }
        try:
            commit(state, event, grant, auth_key, version, held_at)
        except TransactionConflict:
            continue
        return approval_response(run_id, request_id, event, False, now)



def approval_response(run_id, request_id, event, replayed, now):
    outcome = event["responseSummary"]
    holds = [{**hold, "size": int(hold["size"])} for hold in outcome["holds"]]
    return {
        "runId": run_id, "requestId": request_id, "serverTime": now.isoformat(),
        "originalRequestId": event["requestId"], "resultingVersion": int(event["resultingVersion"]),
        "replayed": replayed, "outcome": {"holds": holds},
    }
