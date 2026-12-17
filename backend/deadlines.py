"""Server-time offer, hold and pre-departure deadline rules."""
from datetime import datetime, timedelta, timezone


OFFER_DURATION = timedelta(minutes=15)
OFFER_WARNING = timedelta(minutes=2)
HOLD_DURATION = timedelta(minutes=5)
PRE_DEPARTURE = {"HELD", "ACCEPTED"}


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Expected a timestamp with a timezone")
    return parsed.astimezone(timezone.utc)


def before_deadline(value, now):
    try:
        return timestamp(value) > now
    except (TypeError, ValueError):
        return False


def offer_deadline_issue(site, now):
    if site.get("offerStatus") == "WITHDRAWN":
        return "OFFER_WITHDRAWN"
    if (site.get("offerStatus") != "ACTIVE" or not site.get("offerId")
            or not site.get("validUntil") or site.get("offeredTotal") is None):
        return "NO_CONFIRMED_OFFER"
    return None if before_deadline(site["validUntil"], now) else "OFFER_EXPIRED"


def predeparture_deadline_issue(board, group, now):
    """The shared guard used before a held or accepted party can proceed."""
    referral = group.get("referral") or {}
    issue = offer_deadline_issue(board["shelters"].get(referral.get("shelterId"), {}), now)
    if issue:
        return issue
    if not before_deadline(referral.get("holdUntil"), now):
        return "HOLD_EXPIRED"
    return None


def due_referrals(board, now):
    due = {}
    for group_id, group in sorted(board["groups"].items()):
        if group["status"] in PRE_DEPARTURE and group.get("referral"):
            reason = predeparture_deadline_issue(board, group, now)
            if reason in {"OFFER_EXPIRED", "HOLD_EXPIRED"}:
                due[group_id] = reason
    return due


def reopen(group):
    group["status"] = "OPEN"
    return group.pop("referral")


def effective_board(board, now):
    """Project overdue holds as OPEN without a database write."""
    due = due_referrals(board, now)
    if not due:
        return board, due
    groups = board["groups"].copy()
    for group_id in due:
        groups[group_id] = groups[group_id].copy()
        reopen(groups[group_id])
    return {**board, "groups": groups}, due


def deadline_label(site, now):
    issue = offer_deadline_issue(site, now)
    if issue:
        return {
            "NO_CONFIRMED_OFFER": "UNKNOWN", "OFFER_WITHDRAWN": "WITHDRAWN", "OFFER_EXPIRED": "STALE",
        }[issue]
    return "EXPIRING" if timestamp(site["validUntil"]) - now <= OFFER_WARNING else "CONFIRMED"
