/** Replay the Phase 12 matched scenario using independent hosted role sessions. */
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { browserTrial } from "./browser_trial.mjs";

const [chrome, file, api, out] = process.argv.slice(2);
const fixture = JSON.parse(readFileSync(file, "utf8"));
const sessions = Object.fromEntries(["desk", "volunteer", "caretaker-a", "caretaker-b"].map((role) =>
  [role, browserTrial({ chrome, fixture, api, out: join(out, role) })]));
const result = { fixtureVersion: fixture.fixtureVersion, participantCount: 0,
  environment: "Scripted hosted workflow, four terminal-driven Chrome processes", passed: false, checks: {} };
const family = "[data-case=F4]";
let checkpoint;

async function open(role, actor, width = 360) {
  const browser = sessions[role];
  return { browser, page: await browser.page("phase12", actor, width) };
}
const text = (target, phrase, within) => target.browser.text(target.page, phrase, within);
const click = (target, label, within) => target.browser.click(target.page, label, within);
const run = (target, fn, ...args) => target.browser.evaluate(target.page, fn, ...args);
const version = (target, number) => text(target, ` · v${number}`, ".sync-strip");

async function board(target, path = "board") {
  const response = await target.browser.apiRead(target.page, path);
  assert.equal(response.status, 200);
  return response.body;
}

async function frame(target, file, selector) {
  await run(target, (selector) => {
    const trace = document.querySelector(".trace");
    if (trace) trace.style.visibility = "hidden";
    document.querySelector(selector)?.scrollIntoView({ block: "center" });
  }, selector);
  await target.browser.capture(target.page, file);
}

async function button(target, label) {
  return target.browser.buttonState(target.page, label);
}

try {
  checkpoint = "opening four independent roles";
  const desk = await open("desk", "coordinator-a", 1050);
  const requester = await open("volunteer", "volunteer-a");
  const a = await open("caretaker-a", "caretaker-a");
  const b = await open("caretaker-b", "caretaker-b");
  const start = await board(desk);
  assert.equal(start.version, 0);
  assert.equal(start.groups.F4.status, "OPEN");
  assert.equal(start.shelters.A.usablePlaces, 4);
  assert.equal(start.shelters.B.freshness, "STALE");
  assert.equal(start.shelters.C.usablePlaces, 0);
  await text(requester, "Wait for confirmation", ".instruction");
  const started = Date.now();

  checkpoint = "household reservation and first acceptance";
  await click(desk, "Approve Raahat plan");
  await text(desk, "Reservation confirmed.");
  await version(requester, 1);
  await text(requester, "Wait for confirmation", ".instruction");
  assert.equal(await button(requester, "Request departure"), null);
  await version(a, 1);
  await click(a, "Accept", family);
  await text(a, "Accept confirmed.");

  checkpoint = "facilitator closes A before departure";
  await run(a, () => {
    const native = window.fetch.bind(window);
    window.fetch = async (url, init) => {
      const reply = await native(url, init);
      if (String(url).endsWith("/offer") && JSON.parse(init?.body ?? "{}").action === "withdraw" && reply.ok) {
        window.phase12Withdrawal = { acknowledgedAt: Date.now(), serverTime: (await reply.clone().json()).serverTime };
      }
      return reply;
    };
  });
  await click(a, "Withdraw offer");
  await click(a, "Confirm withdrawal");
  await text(a, "Withdrawal confirmed.");
  const withdrawal = await run(a, () => window.phase12Withdrawal);
  assert.ok(withdrawal.acknowledgedAt && withdrawal.serverTime);
  const cueAt = withdrawal.acknowledgedAt + fixture.backupCueDelaySeconds * 1000;
  await version(desk, 3);
  await text(desk, "No confirmed placement available");
  await text(desk, "Offer expired", ".eligibility");
  await text(desk, "No usable places", ".eligibility");
  await version(requester, 3);
  await text(requester, "Wait for confirmation", ".instruction");
  assert.equal(await button(requester, "Request departure"), null);
  assert.equal(await run(requester, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await frame(requester, "waiting-after-withdrawal.png", ".volunteer-case");
  result.checks.waitedDuringNoPlacement = true;

  checkpoint = "matched backup cue and renewed acceptance";
  await delay(Math.max(0, cueAt - Date.now()));
  assert.ok(Date.now() >= cueAt);
  const gap = await board(desk);
  assert.equal(gap.version, 3);
  assert.equal(gap.shelters.B.freshness, "STALE");
  assert.equal(gap.groups.F4.status, "OPEN");
  await version(b, 3);
  await click(b, "Update total");
  await run(b, () => {
    const field = document.querySelector('input[type="number"]');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(field, "4");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(b, "Save offer");
  await text(b, "Offer update confirmed.");
  await version(desk, 4);
  const plan = await board(desk, "plan");
  assert.deepEqual(plan.assignments.map(({ groupId, shelterId, size }) => ({ groupId, shelterId, size })),
    [{ groupId: "F4", shelterId: "B", size: 4 }]);
  await click(desk, "Approve Raahat plan");
  await text(desk, "Reservation confirmed.");
  await version(requester, 5);
  assert.equal(await button(requester, "Request departure"), null);
  await version(b, 5);
  await click(b, "Accept", family);
  await text(b, "Accept confirmed.");
  await text(requester, "Request departure", ".instruction");

  checkpoint = "departure pending and confirmed arrival";
  await run(requester, () => {
    const native = window.fetch.bind(window);
    window.fetch = async (url, init) => {
      const response = await native(url, init);
      if (String(url).endsWith("/actions") && JSON.parse(init?.body ?? "{}").action === "depart" && response.ok) {
        await new Promise((resolve) => { window.releasePhase12Departure = resolve; });
      }
      return response;
    };
  });
  await click(requester, "Request departure");
  await requester.browser.until(requester.page, "successful departure response held for the scripted UI check",
    () => Boolean(window.releasePhase12Departure));
  await text(requester, "Sending action. Wait for confirmation.");
  assert.equal(await run(requester, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await frame(requester, "departure-pending.png", ".notice.warning");
  await run(requester, () => { window.releasePhase12Departure(); });
  await text(requester, "Proceed together to Shelter B", "[data-testid=travel]");
  await version(b, 7);
  await click(b, "Confirm arrival", family);
  await text(b, "Confirm arrival confirmed.");

  const views = [["coordinator", desk], ["volunteer", requester], ["caretaker-a", a], ["caretaker-b", b]];
  for (const [label, target] of views) {
    checkpoint = `wait for the ${label} to show arrival version`;
    await target.browser.text(target.page, " · v8", ".sync-strip", 20000);
  }
  for (const [label, target] of views) {
    checkpoint = `reload the ${label} at arrival version`;
    // Each reload performs a new burst of reads alongside normal polling.
    await delay(1200);
    await target.browser.command("Page.reload", { ignoreCache: true }, target.page.sessionId);
    await target.browser.text(target.page, " · v8", ".sync-strip", 22000);
  }
  checkpoint = "verify role views and durable result";
  await text(requester, "Arrival confirmed", ".instruction");
  await text(b, "Confirmed arrivals · 1");
  await frame(requester, "confirmed-arrival.png", ".volunteer-case");
  const final = await board(desk);
  const history = await board(desk, "events");
  assert.deepEqual(history.events.map((event) => event.operation), [
    "APPROVE_PLAN", "ACCEPT_REFERRAL", "WITHDRAW_OFFER", "UPDATE_OFFER",
    "APPROVE_PLAN", "ACCEPT_REFERRAL", "DEPART_REFERRAL", "CONFIRM_ARRIVAL",
  ]);
  assert.ok(Date.parse(history.events[3].occurredAt) - Date.parse(history.events[2].occurredAt) >= 30000);
  assert.equal(final.groups.F4.status, "ARRIVED");
  assert.equal(final.groups.F4.referral.shelterId, "B");
  assert.equal(final.groups.F4.createdAt, start.groups.F4.createdAt);
  assert.deepEqual(final.groups.P2, start.groups.P2);
  assert.equal(final.shelters.A.committedPlaces, 0);
  assert.equal(final.shelters.B.committedPlaces, 4);
  assert.equal(final.shelters.B.usablePlaces, 0);
  assert.ok(Date.now() - started < 8 * 60 * 1000);
  Object.assign(result.checks, { withdrawnBeforeDeparture: true, backupCueMetThirtySeconds: true,
    freshReservationAndAcceptance: true, hiddenDirectionsWhileDeparturePending: true,
    originalRequestTimePreserved: true, unrelatedArrivalPreserved: true,
    agreementAfterReload: true, peopleAtB: 4, newArrivals: 1, completedWithinScriptedRoundLimit: true });
  result.ledgerOperations = history.events.map((event) => event.operation);
  result.passed = true;
  console.log("Scripted hosted handoff passed, including the 30-second cue, pending reply, and one arrival.");
} catch (error) {
  result.failure = { checkpoint, error: error.name,
    expectedView: /^Timed out:/.test(error.message) ? error.message : undefined };
  throw error;
} finally {
  result.checkedAtUtc = new Date().toISOString();
  writeFileSync(join(out, "relay.json"), JSON.stringify(result, null, 2) + "\n");
  for (const browser of Object.values(sessions)) browser.browser.kill();
}
