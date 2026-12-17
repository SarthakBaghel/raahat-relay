"""Read-only allocation policies for one bounded shelter run."""
from datetime import datetime, timezone
from itertools import combinations
from math import asin, cos, radians, sin, sqrt
from time import perf_counter


COMMITTED = {"HELD", "ACCEPTED", "IN_TRANSIT", "REVIEW", "ARRIVED"}
CATEGORIES = {"FAMILY", "GENERAL"}
LIMIT = 6
METHODS = ("nearestFirst", "bestFit", "raahat")
UNSPECIFIED_TIME = datetime.max.replace(tzinfo=timezone.utc)


class PlanningLimit(ValueError):
    """The board exceeds the supported number of groups or shelters."""


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Expected a timestamp with a timezone")
    return parsed.astimezone(timezone.utc)


def offer_state(site, now, committed):
    if site.get("offerStatus") == "WITHDRAWN":
        return "OFFER_WITHDRAWN"
    if (site.get("offerStatus") != "ACTIVE" or not site.get("offerId")
            or not site.get("validUntil") or site.get("offeredTotal") is None):
        return "NO_CONFIRMED_OFFER"
    if timestamp(site["validUntil"]) <= now:
        return "OFFER_EXPIRED"
    if site.get("reviewReason") or int(site["offeredTotal"]) < committed:
        return "SITE_REVIEW"
    return "CURRENT"


def capacity(board, site_id, now):
    site = board["shelters"][site_id]
    total = site.get("offeredTotal")
    committed = sum(
        int(group["size"]) for group in board["groups"].values()
        if group["status"] in COMMITTED
        and (group.get("referral") or {}).get("shelterId") == site_id
    )
    state = offer_state(site, now, committed)
    total = None if total is None else int(total)
    return {
        "offeredTotal": total,
        "committedPlaces": committed,
        "usablePlaces": total - committed if state == "CURRENT" else 0,
    }, state


def shelter_capacity(board, site_id, now):
    return capacity(board, site_id, now)[0]


def distance_metres(board, group, site_id):
    # Synthetic fixtures can supply distances directly. Live landmarks can
    # instead use reviewed, coarse points from the board.
    metres = group.get("distanceMetres", {}).get(site_id)
    if metres is not None:
        return int(metres)
    points = board.get("landmarkPoints", {})
    start = points.get(group.get("landmarkId"))
    end = points.get(board["shelters"][site_id].get("landmarkId"))
    if not start or not end:
        return None
    lat1, lon1 = (radians(float(start[key])) for key in ("latitude", "longitude"))
    lat2, lon2 = (radians(float(end[key])) for key in ("latitude", "longitude"))
    term = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return round(2 * 6371000 * asin(sqrt(min(1.0, term))))


def exact(groups, sizes, choices, room):
    """Maximize the documented objective in order, pruning strictly lower headcount."""
    best_score = None
    best = {}
    current = {}
    room = room.copy()
    suffix = [0] * (len(groups) + 1)
    for index in reversed(range(len(groups))):
        group = groups[index]
        suffix[index] = suffix[index + 1] + (sizes[group] if choices[group] else 0)

    def search(index, people, unknown, distance):
        nonlocal best_score, best
        if best_score is not None and people + suffix[index] < -best_score[0]:
            return
        if index == len(groups):
            score = (
                -people, -len(current), unknown, distance,
                tuple(group not in current for group in groups),
                tuple(current.get(group, "") for group in groups),
            )
            if best_score is None or score < best_score:
                best_score, best = score, current.copy()
            return

        group = groups[index]
        size = sizes[group]
        for site, metres in choices[group].items():
            if room[site] < size:
                continue
            room[site] -= size
            current[group] = site
            search(index + 1, people + size, unknown + (metres is None), distance + (metres or 0))
            del current[group]
            room[site] += size
        search(index + 1, people, unknown, distance)

    search(0, 0, 0, 0)
    return best


def greedy(groups, sizes, choices, room, best_fit):
    room = room.copy()
    original_order = {group: i for i, group in enumerate(groups)}
    if best_fit:
        groups = sorted(groups, key=lambda group: (-sizes[group], original_order[group]))
    assigned = {}
    for group in groups:
        size = sizes[group]

        def rank(site):
            metres = choices[group][site]
            return (room[site] - size if best_fit else 0, metres is None, metres or 0, site)

        site = min((site for site in choices[group] if room[site] >= size), key=rank, default=None)
        if site is not None:
            assigned[group] = site
            room[site] -= size
    return assigned


def exclusion(group, shelter, site_state, usable):
    category = shelter.get("category")
    if shelter.get("categoryRestriction") or category not in CATEGORIES:
        return "CATEGORY_RESTRICTED"
    if group.get("requirement") not in CATEGORIES or group["requirement"] != category:
        return "CATEGORY_MISMATCH"
    if site_state != "CURRENT":
        return site_state
    if shelter["offerId"] in group.get("declinedOfferIds", []):
        return "OFFER_PREVIOUSLY_DECLINED"
    if int(group["size"]) <= 0 or int(group["size"]) > usable:
        return "INSUFFICIENT_PLACES"
    return None


def pending_case(group, groups, sizes, eligible, assignment, now):
    created = groups[group].get("createdAt")
    wait = None if not created else max(0, int((now - timestamp(created)).total_seconds()))
    proof = None
    if eligible and created:
        for site in eligible:
            occupants = [
                other for other, target in assignment.items()
                if target == site and groups[other].get("createdAt")
                and timestamp(groups[other]["createdAt"]) > timestamp(created)
            ]
            # This statement is only made when replacing the specific proposed
            # groups with the older group preserves headcount at that site.
            for count in range(2, len(occupants) + 1):
                swap = next((pair for pair in combinations(occupants, count)
                             if sum(sizes[item] for item in pair) == sizes[group]), None)
                if swap:
                    proof = {
                        "objective": "WHOLE_GROUP_COUNT", "shelterId": site,
                        "newerGroupIds": list(swap), "peopleInEitherOption": sizes[group],
                    }
                    break
            if proof:
                break
    reason = "ELIGIBLE_WAITING_IN_PLAN" if eligible else "NO_ELIGIBLE_CURRENT_OFFER"
    return {
        "groupId": group, "size": sizes[group], "originalRequestedAt": created,
        "waitSeconds": wait, "olderWaitAlert": wait is not None and wait >= 900,
        "reason": reason, "eligibleShelterIds": list(eligible),
        "nextStep": "REVIEW_PENDING_FAMILY" if eligible else "REQUEST_UPDATED_OFFER",
        "verifiedTradeOff": proof,
    }


def allocation_result(assigned, group_ids, sizes, choices, sites, capacities, states):
    assignments = [
        {"groupId": group, "shelterId": assigned[group], "size": sizes[group],
         "distanceMetres": choices[group][assigned[group]],
         "offerId": sites[assigned[group]]["offerId"], "validUntil": sites[assigned[group]]["validUntil"]}
        for group in group_ids if group in assigned
    ]
    pending = [group for group in group_ids if group not in assigned]
    by_site = {}
    for site, base in capacities.items():
        segments = [{"groupId": row["groupId"], "size": row["size"]} for row in assignments if row["shelterId"] == site]
        by_site[site] = {
            **base, "offerState": states[site], "proposedGroups": segments,
            "freeRemainder": base["usablePlaces"] - sum(row["size"] for row in segments),
            "shortfallPlaces": (
                max(0, base["committedPlaces"] - base["offeredTotal"])
                if states[site] in {"CURRENT", "SITE_REVIEW"} and base["offeredTotal"] is not None else None
            ),
        }
    return {
        "assignments": assignments, "pendingGroupIds": pending, "sites": by_site,
        "peopleRequested": sum(sizes.values()), "peopleProposed": sum(row["size"] for row in assignments),
        "groupsProposed": len(assignments), "groupsWaiting": len(pending),
        "peopleWaiting": sum(sizes[group] for group in pending),
        "distanceMetresKnown": sum(row["distanceMetres"] or 0 for row in assignments),
        "unknownDistanceCount": sum(row["distanceMetres"] is None for row in assignments),
    }


def difference(exact_result, other):
    target = {row["groupId"]: row for row in exact_result["assignments"]}
    baseline = {row["groupId"]: row for row in other["assignments"]}
    changes = []
    for group in sorted(target.keys() | baseline.keys()):
        original = baseline.get(group, {})
        proposed = target.get(group, {})
        if original.get("shelterId") != proposed.get("shelterId"):
            changes.append({
                "groupId": group, "fromShelterId": original.get("shelterId"),
                "toShelterId": proposed.get("shelterId"), "fromDistanceMetres": original.get("distanceMetres"),
                "toDistanceMetres": proposed.get("distanceMetres"),
            })
    return {
        "additionalPeople": exact_result["peopleProposed"] - other["peopleProposed"],
        "additionalGroups": exact_result["groupsProposed"] - other["groupsProposed"],
        "sameAssignments": not changes, "changedAssignments": changes,
        "distanceMetresDifference": (
            exact_result["distanceMetresKnown"] - other["distanceMetresKnown"]
            if not (exact_result["unknownDistanceCount"] or other["unknownDistanceCount"]) else None
        ),
    }


def solve(board, now, explain=True):
    groups, sites = board["groups"], board["shelters"]
    if len(groups) > LIMIT or len(sites) > LIMIT:
        raise PlanningLimit("Planning supports at most six groups and six shelters per run.")
    group_ids = sorted(
        (group for group, row in groups.items() if row["status"] == "OPEN"),
        key=lambda group: (timestamp(groups[group]["createdAt"]) if groups[group].get("createdAt")
                           else UNSPECIFIED_TIME, group),
    )
    sizes = {group: int(groups[group]["size"]) for group in group_ids}
    capacities, states = {}, {}
    for site in sorted(sites):
        capacities[site], states[site] = capacity(board, site, now)

    choices, eligibility = {}, {}
    for group in group_ids:
        choices[group], eligibility[group] = {}, {}
        for site in capacities:
            metres = distance_metres(board, groups[group], site)
            reason = exclusion(groups[group], sites[site], states[site], capacities[site]["usablePlaces"])
            if reason is None:
                choices[group][site] = metres
            if explain:
                confirmed = sites[site].get("confirmedAt")
                eligibility[group][site] = {
                    "category": sites[site].get("category"), "distanceMetres": metres,
                    "usablePlaces": capacities[site]["usablePlaces"],
                    "offerAgeSeconds": max(0, int((now - timestamp(confirmed)).total_seconds())) if confirmed else None,
                    "eligible": reason is None, "reason": reason,
                }

    room = {site: item["usablePlaces"] for site, item in capacities.items()}
    started = perf_counter()
    assigned = exact(group_ids, sizes, choices, room)
    solver_ms = round((perf_counter() - started) * 1000, 3)
    optimal = allocation_result(assigned, group_ids, sizes, choices, sites, capacities, states)
    relevant_ids = sorted({site for options in choices.values() for site in options})
    relevant = [{"shelterId": site, "offerId": sites[site]["offerId"], "validUntil": sites[site]["validUntil"]}
                for site in relevant_ids]
    if not explain:
        return optimal, relevant, {}
    comparisons = {"raahat": optimal}
    for method, best_fit in (("nearestFirst", False), ("bestFit", True)):
        other = greedy(group_ids, sizes, choices, room, best_fit)
        comparisons[method] = allocation_result(other, group_ids, sizes, choices, sites, capacities, states)
    details = {
        "comparisons": comparisons, "eligibility": eligibility,
        "pending": [pending_case(group, groups, sizes, choices[group], assigned, now)
                    for group in optimal["pendingGroupIds"]],
        "tradeOffs": {key: difference(optimal, comparisons[key]) for key in METHODS if key != "raahat"},
        "solverMs": solver_ms,
    }
    return optimal, relevant, details
