"""Fingerprint read-only previews and atomically approve complete allocations."""
from copy import deepcopy
from hashlib import sha256
import json
from uuid import uuid4


if __package__:
    from .deadlines import HOLD_DURATION, PRE_DEPARTURE, before_deadline, effective_board, timestamp
    from .planner import PlanningLimit, shelter_capacity, solve
else:
    from deadlines import HOLD_DURATION, PRE_DEPARTURE, before_deadline, effective_board, timestamp
    from planner import PlanningLimit, shelter_capacity, solve

POLICY = "bounded-allocation-v1"


def active(item, now):
    try:
        return item is not None and timestamp(item["expiresAt"]) > now
    except (KeyError, TypeError, ValueError):
        return False


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return sha256(encoded).hexdigest()


def preview(run_id, board, now, explain=True):
    version = int(board["version"])
    effective, due = effective_board(board, now)
    optimal, offers, details = solve(effective, now, explain=explain)
    if explain:
        details.update(expiryCleanupPending=bool(due), dueGroupIds=list(due))
    assignments = [
        {key: value for key, value in row.items() if key != "distanceMetres"}
        for row in optimal["assignments"]
    ]
    # A pinned hold can reopen a group and change the allocation without a
    # version change, even when its site currently has no room for anyone else.
    deadlines = [offer["validUntil"] for offer in offers]
    for group in effective["groups"].values():
        if group["status"] in PRE_DEPARTURE and group.get("referral"):
            referral = group["referral"]
            site = effective["shelters"].get(referral["shelterId"], {})
            deadlines.extend(value for value in (referral.get("holdUntil"), site.get("validUntil")) if value)
    return {
        "version": version, "assignments": assignments,
        "fingerprint": fingerprint({
            "runId": run_id, "version": version, "assignments": assignments,
            "offers": offers, "policy": POLICY,
        }),
        "validUntil": min(deadlines, key=timestamp, default=None),
        **details,
    }


class ApprovalError(Exception):
    def __init__(self, status, code, message, version=None):
        super().__init__(message)
        self.status, self.code, self.version = status, code, version


class TransactionConflict(Exception):
    """A cancelled conditional or conflicting DynamoDB transaction."""


class TransactionUnknown(Exception):
    """The final result was unavailable. Recover using the original key."""


def prepare_approval(run_id, board, body, clock):
    plan = preview(run_id, board, clock(), explain=False)
    if not plan["assignments"] or body["fingerprint"] != plan["fingerprint"]:
        raise ApprovalError(409, "PLAN_CHANGED", "No current matching preview. Refresh the plan.", int(board["version"]))
    now = clock()
    if not before_deadline(plan["validUntil"], now):
        raise ApprovalError(409, "PLAN_CHANGED", "An offer expired. Refresh the plan.", int(board["version"]))
    state = deepcopy(board)
    changes = []
    for assignment in plan["assignments"]:
        referral = {
            "referralId": uuid4().hex, "shelterId": assignment["shelterId"],
            "offerId": assignment["offerId"], "heldAt": now.isoformat(timespec="microseconds"),
            "holdUntil": min(now + HOLD_DURATION, timestamp(assignment["validUntil"])).isoformat(),
        }
        state["groups"][assignment["groupId"]].update(status="HELD", referral=referral)
        changes.append({
            "groupId": assignment["groupId"], **referral, "size": assignment["size"],
            "priorStatus": "OPEN", "nextStatus": "HELD",
        })
    return state, changes, {"holds": changes}, plan["validUntil"]
