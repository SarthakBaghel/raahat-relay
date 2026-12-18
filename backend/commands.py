"""Authorized board commands and idempotent expiry reconciliation."""
from copy import deepcopy
from uuid import uuid4

if __package__:
    from . import handoff, reservation
    from .deadlines import before_deadline, due_referrals, reopen
    from .planner import LIMIT
else:
    import handoff
    import reservation
    from deadlines import before_deadline, due_referrals, reopen
    from planner import LIMIT


Error = reservation.ApprovalError


def authorize(grant, run_id, operation, now, site_id=None, action=None):
    if not reservation.active(grant, now) or grant.get("revoked", False):
        raise Error(401, "AUTH_INVALID", "This invitation is invalid or expired.")
    if grant["runId"] != run_id:
        raise Error(403, "RUN_FORBIDDEN", "This invitation belongs to another run.")
    role = grant["role"]
    if operation == "offer":
        allowed = role == "CARETAKER" and grant.get("allowedShelterId") == site_id
    elif operation == "action":
        allowed = (
            role == "CARETAKER" and bool(grant.get("allowedShelterId"))
            if handoff.ACTIONS[action][0] == "CARETAKER"
            else role in {"VOLUNTEER", "COORDINATOR"} and "allowedShelterId" not in grant
        )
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


def mutate(run_id, request_id, auth_key, command_key, operation, body, read, commit, clock, site_id=None, group_id=None):
    """Read an authorized receipt before dynamic checks, then transact state and event."""
    partition = f"RUN#{run_id}"
    receipt_key = "EVT#" + reservation.fingerprint(command_key)
    action = body.get("action") if operation == "action" else None
    method, route, event_type, result_code = {
        "approve": ("POST", "plans/approve", "APPROVE_PLAN", "APPROVED"),
        "group": ("POST", "groups", "CREATE_GROUP", "GROUP_CREATED"),
        "offer": ("PUT", f"shelters/{site_id}/offer", "UPDATE_OFFER", "OFFER_UPDATED"),
        "action": ("POST", f"groups/{group_id}/actions", handoff.ACTIONS[action][3] if action else None, "REFERRAL_UPDATED"),
        "reconcile": ("POST", "reconcile", "RECONCILE_EXPIRY", "EXPIRY_RECONCILED"),
    }[operation]
    if operation == "offer" and body.get("action") == "withdraw":
        event_type, result_code = "WITHDRAW_OFFER", "OFFER_WITHDRAWN"
    for attempt in range(3):
        grant = read(auth_key, "GRANT")
        authorize(grant, run_id, operation, clock(), site_id, action)
        scope = {name: grant.get(name) for name in ("actorId", "role", "allowedShelterId")}
        payload_hash = reservation.fingerprint({
            **scope, "runId": run_id, "method": method, "route": route, "body": body,
        })
        record = read(partition, receipt_key)
        board = read(partition, "STATE")
        # A concurrent copy may commit between the receipt and board reads.
        # A newer board warrants a second receipt lookup before reporting stale.
        if record is None and board and int(board["version"]) != body["expectedVersion"]:
            record = read(partition, receipt_key)
        now = clock()
        authorize(grant, run_id, operation, now, site_id, action)
        if not reservation.active(board, now):
            raise Error(404, "RUN_UNAVAILABLE", "This trial is unavailable.")
        version = int(board["version"])
        if record is not None:
            if any(record.get(name) != value for name, value in scope.items()):
                raise Error(403, "RECEIPT_FORBIDDEN", "This receipt belongs to another invitation scope.")
            if record["payloadHash"] != payload_hash:
                raise Error(409, "KEY_REUSED", "Use the original request with this key.", version)
            return receipt_response(run_id, request_id, record, True, now)

        if operation == "action":
            handoff.check_target(board, grant, group_id, body)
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
            state, changes, outcome, deadline = (
                handoff.prepare_action(board, grant, group_id, body, now) if operation == "action"
                else handoff.prepare_offer(board, site_id, body, now)
            )

        now = clock()
        authorize(grant, run_id, operation, now, site_id, action)
        if not reservation.active(board, now):
            raise Error(404, "RUN_UNAVAILABLE", "This trial is unavailable.")
        # A deadline can pass while the proposed mutation is being prepared.
        # Clean up the originally read board before any ordinary command is written.
        latest_due = due_referrals(board, now)
        if latest_due != due and latest_due:
            internal = operation != "reconcile"
            state, changes, outcome, _ = prepare_cleanup(board, latest_due)
        if not internal and deadline and not before_deadline(deadline, now):
            raise Error(409, "PLAN_CHANGED", "A deadline passed. Refresh before trying again.", version)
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
            reason = latest_due.get(group_id) if operation == "action" else None
            raise Error(409, reason or "BOARD_RECONCILED", "Expired holds were released. Refresh before trying again.", version + 1)
        return receipt_response(run_id, request_id, event, False, now)
