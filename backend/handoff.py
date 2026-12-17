"""Referral actions and offer changes for the trial handoff."""
from copy import deepcopy
from uuid import uuid4

if __package__:
    from .deadlines import OFFER_DURATION, PRE_DEPARTURE, predeparture_deadline_issue, reopen, timestamp
    from .planner import CATEGORIES, shelter_capacity
    from .reservation import ApprovalError
else:
    from deadlines import OFFER_DURATION, PRE_DEPARTURE, predeparture_deadline_issue, reopen, timestamp
    from planner import CATEGORIES, shelter_capacity
    from reservation import ApprovalError


PROTECTED = {"IN_TRANSIT", "REVIEW", "ARRIVED"}
ACTIONS = {
    "accept": ("CARETAKER", {"HELD"}, "ACCEPTED", "ACCEPT_REFERRAL"),
    "decline": ("CARETAKER", PRE_DEPARTURE, "OPEN", "DECLINE_REFERRAL"),
    "depart": ("REQUESTER", {"ACCEPTED"}, "IN_TRANSIT", "DEPART_REFERRAL"),
    "arrive": ("CARETAKER", {"IN_TRANSIT", "REVIEW"}, "ARRIVED", "CONFIRM_ARRIVAL"),
    "cancel": ("REQUESTER", PRE_DEPARTURE | {"OPEN"}, "CANCELLED", "CANCEL_GROUP"),
    "refuse_arrival": ("CARETAKER", {"IN_TRANSIT"}, "REVIEW", "REFUSE_ARRIVAL"),
}
WITHDRAW_REASONS = ("SITE_CLOSED", "SITE_UNSAFE", "UNABLE_TO_ADMIT", "OTHER")
REFUSAL_REASONS = ("UNABLE_TO_ADMIT", "AT_CAPACITY", "SITE_UNSAFE", "OTHER")


def allows_actor(grant, action, group):
    role = grant["role"]
    required = ACTIONS[action][0]
    if required == "CARETAKER":
        site = (group.get("referral") or {}).get("shelterId")
        return role == "CARETAKER" and site is not None and site == grant.get("allowedShelterId")
    return "allowedShelterId" not in grant and (
        role == "COORDINATOR" or (role == "VOLUNTEER" and group["creatorId"] == grant["actorId"])
    )


def check_target(board, grant, group_id, body):
    group = board["groups"].get(group_id)
    if group is None:
        # Scoped roles must not learn whether an inaccessible ID exists.
        if grant["role"] != "COORDINATOR":
            raise ApprovalError(403, "GROUP_FORBIDDEN", "This invitation cannot act on that group.")
        raise ApprovalError(404, "GROUP_NOT_FOUND", "This group is not in the run.")
    if not allows_actor(grant, body["action"], group):
        raise ApprovalError(403, "GROUP_FORBIDDEN", "This invitation cannot act on that group.")
    referral = group.get("referral") or {}
    if body.get("referralId") != referral.get("referralId"):
        raise ApprovalError(409, "REFERRAL_CHANGED", "The referral changed. Refresh before acting.", int(board["version"]))
    return group


def predeparture_issue(board, group, now):
    referral = group.get("referral") or {}
    site = board["shelters"].get(referral.get("shelterId"), {})
    if (site.get("categoryRestriction") or site.get("category") not in CATEGORIES
            or site.get("category") != group.get("requirement")):
        return "OFFER_INCOMPATIBLE"
    return predeparture_deadline_issue(board, group, now)


def permitted_actions(board, grant, group, now):
    return [
        action for action, (_, statuses, _, _) in ACTIONS.items()
        if group["status"] in statuses and allows_actor(grant, action, group)
        and (action not in {"accept", "depart"} or not predeparture_issue(board, group, now))
    ]


def at_site(board, site_id):
    for group_id, group in sorted(board["groups"].items()):
        if (group.get("referral") or {}).get("shelterId") == site_id:
            yield group_id, group


def update_review_flag(board, site_id):
    site = board["shelters"][site_id]
    groups = list(at_site(board, site_id))
    protected = sum(int(group["size"]) for _, group in groups if group["status"] in PROTECTED)
    if site.get("offerStatus") == "ACTIVE" and site.get("offeredTotal") is not None and protected > int(site["offeredTotal"]):
        site["reviewReason"] = "PROTECTED_SHORTFALL"
    elif any(group["status"] == "REVIEW" for _, group in groups):
        site["reviewReason"] = "REFERRAL_REVIEW"
    else:
        site.pop("reviewReason", None)


def capacity_detail(board, site_id, now):
    site = board["shelters"][site_id]
    capacity = shelter_capacity(board, site_id, now)
    shortfall = (
        max(0, capacity["committedPlaces"] - capacity["offeredTotal"])
        if site.get("reviewReason") == "PROTECTED_SHORTFALL" and capacity["offeredTotal"] is not None else 0
    )
    return {**capacity, "shortfallPlaces": shortfall, "reviewReason": site.get("reviewReason")}


def prepare_action(board, grant, group_id, body, now):
    action = body["action"]
    group = check_target(board, grant, group_id, body)
    _, statuses, next_status, _ = ACTIONS[action]
    prior = group["status"]
    version = int(board["version"])
    if prior not in statuses:
        raise ApprovalError(409, "INVALID_TRANSITION", "This action is unavailable for the current referral state.", version)
    deadline = None
    if action in {"accept", "depart"}:
        issue = predeparture_issue(board, group, now)
        if issue:
            raise ApprovalError(409, issue, "The current offer or hold is no longer valid.", version)
        assigned = group["referral"]
        deadlines = [assigned["holdUntil"], board["shelters"][assigned["shelterId"]]["validUntil"]]
        deadline = min(deadlines, key=timestamp)

    state = deepcopy(board)
    changed = state["groups"][group_id]
    referral = changed.get("referral")
    site_id = referral["shelterId"] if referral else None
    reason = None
    if action == "decline":
        reason = "CARETAKER_DECLINED"
        current_offer = state["shelters"][site_id].get("offerId")
        if current_offer:
            # Retain declines at other sites while their offers are still current.
            offer_ids = {candidate.get("offerId") for candidate in state["shelters"].values()}
            previous = set(changed.get("declinedOfferIds", []))
            changed["declinedOfferIds"] = sorted((previous & offer_ids) | {current_offer})
    elif action == "cancel":
        reason = "CANCELLED_PREDEPARTURE"
    elif action == "refuse_arrival":
        reason = body["reason"]

    field = {"accept": "acceptedAt", "depart": "departedAt", "arrive": "arrivedAt"}.get(action)
    if field:
        referral[field] = now.isoformat()
    if action == "refuse_arrival":
        referral["reason"] = reason
    changed["status"] = next_status
    if next_status in {"OPEN", "CANCELLED"}:
        changed.pop("referral", None)
    if site_id and action in {"arrive", "refuse_arrival"}:
        update_review_flag(state, site_id)

    transition = {
        "groupId": group_id, "priorStatus": prior, "nextStatus": next_status,
        **(referral or {}),
    }
    if reason:
        transition["reason"] = reason
    outcome = {"groupId": group_id, "status": next_status}
    if referral:
        outcome["referralId"] = referral["referralId"]
    if reason:
        outcome["reason"] = reason
    # The requester gets only the target group's transition. Site capacity is
    # part of the assigned caretaker or coordinator's authoritative board.
    if site_id and grant["role"] == "CARETAKER":
        outcome["capacity"] = capacity_detail(state, site_id, now)
    return state, [transition], outcome, deadline


def change_for_offer(group_id, group, next_status, reason):
    prior = group["status"]
    if next_status == "OPEN":
        referral = reopen(group)
    else:
        group["status"] = next_status
        group["referral"]["reason"] = reason
        referral = group["referral"]
    return {"groupId": group_id, **referral, "priorStatus": prior, "nextStatus": next_status, "reason": reason}


def prepare_offer(board, site_id, body, now):
    site = board["shelters"].get(site_id)
    version = int(board["version"])
    if site is None:
        raise ApprovalError(404, "SHELTER_NOT_FOUND", "This shelter is not in the run.")
    if body.get("offerId") != site.get("offerId"):
        raise ApprovalError(409, "OFFER_CHANGED", "The current offer changed. Refresh the board.", version)
    withdraw = body.get("action") == "withdraw"
    if withdraw and (not site.get("offerId") or site.get("offerStatus") != "ACTIVE"):
        raise ApprovalError(409, "OFFER_CHANGED", "There is no current offer to withdraw.", version)
    if not withdraw and (
        site.get("categoryRestriction") or body["category"] not in CATEGORIES or site.get("category") != body["category"]
    ):
        raise ApprovalError(422, "CATEGORY_RESTRICTED", "An offer must use this site's eligible category.")

    state = deepcopy(board)
    updated = state["shelters"][site_id]
    changes = []
    groups = list(at_site(state, site_id))
    if withdraw:
        updated.update(offerStatus="WITHDRAWN", withdrawnAt=now.isoformat(), withdrawalReason=body["reason"])
        for group_id, group in groups:
            if group["status"] in PRE_DEPARTURE:
                changes.append(change_for_offer(group_id, group, "OPEN", "OFFER_WITHDRAWN"))
            elif group["status"] == "IN_TRANSIT":
                changes.append(change_for_offer(group_id, group, "REVIEW", "OFFER_WITHDRAWN"))
    else:
        updated.update(
            offerId="offer-" + uuid4().hex, offeredTotal=body["offeredTotal"], offerStatus="ACTIVE",
            confirmedAt=now.isoformat(), validUntil=(now + OFFER_DURATION).isoformat(),
        )
        updated.pop("withdrawnAt", None)
        updated.pop("withdrawalReason", None)
        committed = sum(int(group["size"]) for _, group in groups if group["status"] in PRE_DEPARTURE | PROTECTED)
        for group_id, group in groups:
            if group["status"] not in PRE_DEPARTURE:
                continue
            if group["requirement"] != updated["category"]:
                changes.append(change_for_offer(group_id, group, "OPEN", "OFFER_INCOMPATIBLE"))
            elif committed > updated["offeredTotal"]:
                changes.append(change_for_offer(group_id, group, "OPEN", "OFFER_REDUCED"))
        protected = sum(int(group["size"]) for _, group in groups if group["status"] in PROTECTED)
        if protected > updated["offeredTotal"]:
            for group_id, group in groups:
                if group["status"] == "IN_TRANSIT":
                    changes.append(change_for_offer(group_id, group, "REVIEW", "PROTECTED_SHORTFALL"))
    update_review_flag(state, site_id)
    result = {
        "shelterId": site_id, **capacity_detail(state, site_id, now),
        **{key: updated[key] for key in ("offerId", "offerStatus", "confirmedAt", "validUntil", "withdrawnAt", "withdrawalReason")
           if key in updated},
        "affectedGroups": [
            {key: change[key] for key in ("groupId", "priorStatus", "nextStatus", "reason")} for change in changes
        ],
    }
    offer_change = {key: value for key, value in result.items() if key != "affectedGroups"}
    offer_change["previousOfferId"] = site.get("offerId")
    return state, [offer_change, *changes], result, None
