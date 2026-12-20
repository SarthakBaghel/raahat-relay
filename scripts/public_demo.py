"""Build a credential-free, fixed-clock replay using Raahat's actual planner and handoff code."""
from datetime import timedelta
from pathlib import Path
import json

from backend import handler, handoff, reservation, source_data
from scripts.phase4_cases import fixture, REFERENCE_TIME

ROOT = Path(__file__).resolve().parents[1]
now = REFERENCE_TIME
directory = source_data.directory_view(json.loads((ROOT / "shelter-snapshot.phase3.local.json").read_text()))
board = fixture("last-four", now)
del board["groups"]["P2"], board["shelters"]["C"]
board["groups"]["G4"]["creatorId"] = "volunteer-b"
board["shelters"]["B"] = {"category": "FAMILY", "offerStatus": "NONE"}
frames = {}
events = []

def snapshot(name, site):
    grants = {
        "coordinator": {"role": "COORDINATOR", "actorId": "coordinator"},
        "volunteer": {"role": "VOLUNTEER", "actorId": "volunteer-a"},
        "caretaker": {"role": "CARETAKER", "actorId": "caretaker", "allowedShelterId": site},
    }
    frame = {key: handler.visible_board(board, grant, now) for key, grant in grants.items()}
    plan = reservation.preview("example", board, now)
    plan.pop("solverMs", None)
    frame.update(plan=plan, time=now.isoformat(), events=events.copy())
    frames[name] = frame

def advance(operation, prepared):
    global board, now
    board, changes, _, _ = prepared
    board["version"] += 1
    events.append(dict(version=board["version"], operation=operation, changes=changes, occurredAt=now.isoformat()))
    now += timedelta(seconds=15)

def approve():
    plan = reservation.preview("example", board, now)
    assert [x["groupId"] for x in plan["assignments"]] == ["F4"]
    advance("APPROVE_PLAN", reservation.prepare_approval("example", board, plan, lambda: now))

def act(action):
    ref = board["groups"]["F4"]["referral"]
    grant = ({"role": "VOLUNTEER", "actorId": "volunteer-a"} if action == "depart" else
             {"role": "CARETAKER", "allowedShelterId": ref["shelterId"]})
    advance(handoff.ACTIONS[action][3], handoff.prepare_action(
        board, grant, "F4", {"action": action, "referralId": ref["referralId"]}, now))

def close(site):
    advance("WITHDRAW_OFFER", handoff.prepare_offer(board, site, {
        "action": "withdraw", "reason": "SITE_CLOSED", "offerId": board["shelters"][site]["offerId"]}, now))

snapshot("start", "A")
approve()
snapshot("held", "A")
act("accept")
snapshot("accepted", "A")
close("A")
snapshot("closed", "A")
advance("UPDATE_OFFER", handoff.prepare_offer(board, "B", {"offeredTotal": 4, "category": "FAMILY"}, now))
snapshot("backup", "B")
approve()
snapshot("heldB", "B")
act("accept")
snapshot("acceptedB", "B")
act("depart")
snapshot("travel", "B")
saved = board, events.copy(), now
act("arrive")
snapshot("arrived", "B")
board, events, now = saved
close("B")
snapshot("review", "B")
assert board["groups"]["F4"]["status"] == "REVIEW"
board, events, now = fixture("fifteen", REFERENCE_TIME), [], REFERENCE_TIME
snapshot("compare", "A")
assert [item["peopleProposed"] for item in frames["compare"]["plan"]["comparisons"].values()] == [15, 12, 12]
# Only synthetic role projections and the public directory leave this build step.
output = ROOT / "frontend/demo/frames.json"
output.write_text(json.dumps({"frames": frames, "directory": directory}, ensure_ascii=False, separators=(",", ":")))
print(len(frames), "demo states verified")
