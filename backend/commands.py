"""Authorized board commands and idempotent expiry reconciliation."""
from copy import deepcopy
from uuid import uuid4

if __package__:
    from . import reservation
    from .deadlines import OFFER_DURATION, before_deadline, due_referrals, reopen
    from .planner import CATEGORIES, LIMIT, shelter_capacity
else:
    import reservation
    from deadlines import OFFER_DURATION, before_deadline, due_referrals, reopen
    from planner import CATEGORIES, LIMIT, shelter_capacity


Error = reservation.ApprovalError


def authorize(grant, run_id, operation, now, site_id=None):
    if not reservation.active(grant, now) or grant.get("revoked", False):
        raise Error(401, "AUTH_INVALID", "This invitation is invalid or expired.")
    if grant["runId"] != run_id:
        raise Error(403, "RUN_FORBIDDEN", "This invitation belongs to another run.")
    role = grant["role"]
    if operation == "offer":
        allowed = role == "CARETAKER" and grant.get("allowedShelterId") == site_id
    elif operation == "group":
        allowed = role in {"VOLUNTEER", "COORDINATOR"} and "allowedShelterId" not in grant
    else:
        allowed = role == "COORDINATOR" and "allowedShelterId" not in grant
    if not allowed:
        raise Error(403, "ROLE_FORBIDDEN", "This invitation cannot perform that action.")


def prepare_group(board, grant, body, now):
    if len(board["groups"]) >= LIMIT:
        raise Error(409, "GROUP_LIMIT", "This run already has six groups.", int(board["version"]))
    landmarks = set(board.get("landmarkPoints", {}))
    landmarks.update(row.get("landmarkId") for row in board["shelters"].values())
    landmarks.update(row.get("landmarkId") for row in board["groups"].values())
    if body["landmarkId"] not in landmarks:
        raise Error(422, "LANDMARK_NOT_LISTED", "Use a landmark listed for this trial.")
    state = deepcopy(board)
    group_id = "group-" + uuid4().hex
    state["groups"][group_id] = {
        "size": body["size"], "requirement": body["requirement"], "landmarkId": body["landmarkId"],
        "creatorId": grant["actorId"], "createdAt": now.isoformat(), "status": "OPEN", "declinedOfferIds": [],
    }
    return state, [{"groupId": group_id, "nextStatus": "OPEN"}], {"groupId": group_id}, None


def prepare_offer(board, site_id, body, now):
    site = board["shelters"].get(site_id)
    version = int(board["version"])
    if site is None:
        raise Error(404, "SHELTER_NOT_FOUND", "This shelter is not in the run.")
    if body.get("offerId") != site.get("offerId"):
        raise Error(409, "OFFER_CHANGED", "The current offer changed. Refresh the board.", version)
    if site.get("categoryRestriction") or body["category"] not in CATEGORIES or site.get("category") != body["category"]:
        raise Error(422, "CATEGORY_RESTRICTED", "An offer must use this site's eligible category.")
    if body["offeredTotal"] < shelter_capacity(board, site_id, now)["committedPlaces"]:
        raise Error(409, "COMMITMENTS_EXCEED_OFFER", "This offer would undercut existing commitments.", version)

    state = deepcopy(board)
    updated = state["shelters"][site_id]
    updated.update(
        offerId="offer-" + uuid4().hex, offeredTotal=body["offeredTotal"], offerStatus="ACTIVE",
        confirmedAt=now.isoformat(), validUntil=(now + OFFER_DURATION).isoformat(),
    )
    result = {
        "shelterId": site_id, **{key: updated[key] for key in ("offerId", "offeredTotal", "confirmedAt", "validUntil")},
        **shelter_capacity(state, site_id, now),
    }
    changes = [{**result, "previousOfferId": site.get("offerId")}]
    return state, changes, result, None


def prepare_cleanup(board, due):
    state = deepcopy(board)
    changes = []
    for group_id, reason in due.items():
        group = state["groups"][group_id]
        status = group["status"]
        closed = reopen(group)
        changes.append({
            "groupId": group_id, **closed, "priorStatus": status, "nextStatus": "OPEN", "reason": reason,
        })
    return state, changes, {"releasedGroupIds": list(due), "previewNeeded": bool(due)}, None


def receipt_response(run_id, request_id, record, replayed, now):
    return {
        "runId": run_id, "requestId": request_id, "serverTime": now.isoformat(),
        "originalRequestId": record["requestId"], "resultingVersion": int(record["resultingVersion"]),
        "replayed": replayed, "outcome": record["responseSummary"],
    }


def mutate(run_id, request_id, auth_key, command_key, operation, body, read, commit, clock, site_id=None):
    """Read an authorized receipt before dynamic checks, then transact state and event."""
    partition = f"RUN#{run_id}"
    receipt_key = "EVT#" + reservation.fingerprint(command_key)
    method, route, event_type, result_code = {
        "approve": ("POST", "plans/approve", "APPROVE_PLAN", "APPROVED"),
        "group": ("POST", "groups", "CREATE_GROUP", "GROUP_CREATED"),
        "offer": ("PUT", f"shelters/{site_id}/offer", "UPDATE_OFFER", "OFFER_UPDATED"),
        "reconcile": ("POST", "reconcile", "RECONCILE_EXPIRY", "EXPIRY_RECONCILED"),
    }[operation]
    for attempt in range(3):
        grant = read(auth_key, "GRANT")
        authorize(grant, run_id, operation, clock(), site_id)
        scope = {name: grant.get(name) for name in ("actorId", "role", "allowedShelterId")}
        payload_hash = reservation.fingerprint({
            **scope, "runId": run_id, "method": method, "route": route, "body": body,
        })
        record = read(partition, receipt_key)
        board = read(partition, "STATE")
        now = clock()
        authorize(grant, run_id, operation, now, site_id)
        if not reservation.active(board, now):
            raise Error(404, "RUN_UNAVAILABLE", "This trial is unavailable.")
        version = int(board["version"])
        if record is not None:
            if any(record.get(name) != value for name, value in scope.items()):
                raise Error(403, "RECEIPT_FORBIDDEN", "This receipt belongs to another invitation scope.")
            if record["payloadHash"] != payload_hash:
                raise Error(409, "KEY_REUSED", "Use the original request with this key.", version)
            return receipt_response(run_id, request_id, record, True, now)

        due = due_referrals(board, now)
        internal = bool(due and operation != "reconcile")
        if not internal and version != body["expectedVersion"]:
            raise Error(409, "STALE_VERSION", "The board changed. Refresh the board.", version)
        if operation == "reconcile" and not due:
            return receipt_response(run_id, request_id, {
                "requestId": request_id, "resultingVersion": version,
                "responseSummary": {"releasedGroupIds": [], "previewNeeded": False},
            }, False, now)
        if attempt == 2:
            raise reservation.TransactionUnknown

        if internal or operation == "reconcile":
            state, changes, outcome, deadline = prepare_cleanup(board, due)
        elif operation == "approve":
            state, changes, outcome, deadline = reservation.prepare_approval(run_id, board, body, clock)
        elif operation == "group":
            state, changes, outcome, deadline = prepare_group(board, grant, body, now)
        else:
            state, changes, outcome, deadline = prepare_offer(board, site_id, body, now)

        now = clock()
        authorize(grant, run_id, operation, now, site_id)
        if not reservation.active(board, now):
            raise Error(404, "RUN_UNAVAILABLE", "This trial is unavailable.")
        if deadline and not before_deadline(deadline, now):
            raise Error(409, "PLAN_CHANGED", "An offer expired. Refresh the plan.", version)
        # A deadline can pass while the proposed mutation is being prepared.
        # Clean up the originally read board before any ordinary command is written.
        latest_due = due_referrals(board, now)
        if latest_due != due and latest_due:
            internal = operation != "reconcile"
            state, changes, outcome, _ = prepare_cleanup(board, latest_due)
        checked_at = now.isoformat(timespec="microseconds")
        state.update(version=version + 1, updatedAt=checked_at)
        event_key = ("EVT#internal-expiry-" + str(version)) if internal else receipt_key
        event = {
            "PK": partition, "SK": event_key, **scope, "requestId": request_id,
            "operation": "RECONCILE_EXPIRY" if internal else event_type,
            "payloadHash": reservation.fingerprint({"internalExpiryVersion": version}) if internal else payload_hash,
            "resultingVersion": version + 1, "occurredAt": checked_at, "changes": changes,
            "resultCode": "EXPIRY_RECONCILED" if internal else result_code,
            "responseSummary": outcome, "purgeAt": board["purgeAt"],
        }
        try:
            commit(state, event, grant, auth_key, version, checked_at)
        except reservation.TransactionConflict:
            continue
        if internal:
            raise Error(409, "BOARD_RECONCILED", "Expired holds were released. Refresh before trying again.", version + 1)
        return receipt_response(run_id, request_id, event, False, now)
