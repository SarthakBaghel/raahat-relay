/** Rehearse the hosted handoff in independent terminal-driven browser sessions. */
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { browserTrial } from "./browser_trial.mjs";

const [chrome, fixtureFile, api, out, only] = process.argv.slice(2);
const fixture = JSON.parse(readFileSync(fixtureFile, "utf8"));
mkdirSync(out, { recursive: true, mode: 0o700 });
const session = {
  desk: browserTrial({ chrome, fixture, api, out: join(out, "desk") }),
  volunteer: browserTrial({ chrome, fixture, api, out: join(out, "volunteer") }),
  caretaker: browserTrial({ chrome, fixture, api, out: join(out, "caretaker") }),
};
const results = { environment: "Three independent headless Chrome processes using the hosted app and AWS API",
  physicalDevicesUsed: false, rehearsals: [], capture: [] };

async function checkpoint(device, page, label, enabled, focus) {
  if (!enabled) return;
  const file = `step-${String(results.capture.length + 1).padStart(2, "0")}.png`;
  await session[device].evaluate(page, (focus) => {
    const trace = document.querySelector(".trace");
    if (trace) trace.style.visibility = "hidden";
    window.scrollTo(0, 0);
    if (focus) document.querySelector(focus)?.scrollIntoView({ block: "center" });
  }, focus);
  await session[device].capture(page, file);
  results.capture.push({ file: `${device}/${file}`, label });
}

async function arrivedBoard(device, page, version, phrase, selector, started) {
  const helper = session[device];
  await helper.until(page, `${device} sees ${phrase}`, (version, phrase, selector) => {
    const sync = document.querySelector(".sync-strip")?.textContent;
    return sync?.includes(` · v${version}`) && document.querySelector(selector)?.textContent.includes(phrase);
  }, [version, phrase, selector], 12300);
  const polls = page.reads.filter((time) => time >= started).length;
  assert.ok(polls >= 1 && polls <= 2, `${device} saw ${phrase} after ${polls} successful board responses`);
  return { device, version, successfulBoardReads: polls, elapsedMs: Date.now() - started };
}

async function setOffer(page, total = 4) {
  await session.caretaker.click(page, "Update total");
  await session.caretaker.evaluate(page, (total) => {
    const input = document.querySelector('input[type="number"]');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, String(total));
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, total);
  await session.caretaker.click(page, "Save offer");
  await session.caretaker.text(page, "Offer update confirmed.");
}

async function handoff(name, capture) {
  const desk = await session.desk.page(name, "coordinator-a");
  const volunteer = await session.volunteer.page(name, "volunteer-a", 360);
  const caretaker = await session.caretaker.page(name, "caretaker-a", 360);
  const start = await session.desk.apiRead(desk, "board");
  assert.equal(start.body.version, 0);
  assert.deepEqual(start.body.groups, {});
  assert.equal(start.body.shelters.A.offerStatus, "NONE");
  const run = await session.desk.evaluate(desk, () => JSON.parse(sessionStorage.getItem("raahat-invitation")).run);
  await setOffer(caretaker);
  await session.desk.text(desk, "4 offered · 0 committed · 4 usable", "[data-board-site=A]");
  await session.volunteer.text(volunteer, " · v1", ".sync-strip");
  await checkpoint("caretaker", caretaker, "Caretaker confirms four available places", capture);

  const observations = [];
  let now = Date.now();
  await session.volunteer.click(volunteer, "Create request");
  await session.volunteer.text(volunteer, "Request confirmed.");
  observations.push(await arrivedBoard("desk", desk, 2, "Waiting", ".queue + .case-row", now));
  const initial = await session.volunteer.apiRead(volunteer, "board");
  const [groupId] = Object.keys(initial.body.groups);
  assert.ok(groupId);
  await checkpoint("volunteer", volunteer, "Four people request shelter together", capture);

  now = Date.now();
  await session.desk.click(desk, "Approve Raahat plan");
  await session.desk.text(desk, "Reservation confirmed.");
  const caseRow = `[data-case="${groupId}"]`;
  observations.push(...await Promise.all([
    arrivedBoard("caretaker", caretaker, 3, "Reserved", caseRow, now),
    arrivedBoard("volunteer", volunteer, 3, "Reserved", ".volunteer-case .badge", now),
  ]));
  assert.equal(await session.volunteer.evaluate(volunteer, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await checkpoint("desk", desk, "Coordinator reserves four places", capture, "[data-board-site=A]");

  now = Date.now();
  await session.caretaker.click(caretaker, "Accept", caseRow);
  await session.caretaker.text(caretaker, "Accept confirmed.");
  observations.push(...await Promise.all([
    arrivedBoard("volunteer", volunteer, 4, "Request departure", ".instruction", now),
    arrivedBoard("desk", desk, 4, "Accepted", ".queue + .case-row", now),
  ]));
  assert.equal(await session.volunteer.evaluate(volunteer, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await checkpoint("caretaker", caretaker, "Caretaker accepts the referral", capture, caseRow);
  await checkpoint("volunteer", volunteer, "Volunteer can request departure", capture);

  if (capture) {
    await session.volunteer.evaluate(volunteer, () => {
      const nativeFetch = window.fetch.bind(window);
      window.rehearsalSends = [];
      window.fetch = async (url, init) => {
        const reply = await nativeFetch(url, init);
        if (String(url).endsWith("/actions") && JSON.parse(init?.body ?? "{}").action === "depart") {
          window.rehearsalSends.push({ key: init.headers["Idempotency-Key"], body: init.body, status: reply.status });
          if (window.rehearsalSends.length === 1 && reply.status === 200) throw new TypeError("Simulated lost reply");
        }
        return reply;
      };
    });
  }
  now = Date.now();
  const departureObservers = Promise.all([
    arrivedBoard("caretaker", caretaker, 5, "Departed", caseRow, now),
    arrivedBoard("desk", desk, 5, "Departed", ".queue + .case-row", now),
  ]);
  // Observers start at the mutation. The volunteer's retry could take several polls.
  departureObservers.catch(() => {});
  await session.volunteer.click(volunteer, "Request departure");
  if (capture) {
    await session.volunteer.text(volunteer, "Action outcome unconfirmed.");
    assert.equal(await session.volunteer.evaluate(volunteer, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
    await checkpoint("volunteer", volunteer, "Lost reply simulation: wait and retry", capture);
    await session.volunteer.click(volunteer, "Retry original action");
    await session.volunteer.text(volunteer, "Original receipt recovered.");
    assert.equal(await session.volunteer.evaluate(volunteer, () => {
      const [initial, retry] = window.rehearsalSends;
      return window.rehearsalSends.length === 2 && initial.key === retry.key && initial.body === retry.body
        && initial.status === 200 && retry.status === 200;
    }), true);
  }
  await session.volunteer.text(volunteer, "Proceed together", "[data-testid=travel]");
  observations.push(...await departureObservers);
  await checkpoint("volunteer", volunteer, "Server confirms departure", capture);

  if (capture) await session.caretaker.evaluate(caretaker, () => {
    const nativeFetch = window.fetch.bind(window);
    window.fetch = async (url, init) => {
      const reply = await nativeFetch(url, init);
      if (String(url).endsWith("/actions") && JSON.parse(init?.body ?? "{}").action === "arrive" && reply.ok) {
        const body = await reply.clone().json();
        window.arrivalReceipt = { requestId: body.requestId, version: body.resultingVersion, replayed: body.replayed };
      }
      return reply;
    };
  });
  now = Date.now();
  await session.caretaker.click(caretaker, "Confirm arrival", caseRow);
  await session.caretaker.text(caretaker, "Confirm arrival confirmed.");
  observations.push(...await Promise.all([
    arrivedBoard("volunteer", volunteer, 6, "Arrival confirmed", ".instruction", now),
    arrivedBoard("desk", desk, 6, "Arrival confirmed", ".event-list", now),
  ]));
  await checkpoint("volunteer", volunteer, "Arrival confirmed by the caretaker", capture);
  await checkpoint("desk", desk, "Coordinator ledger shows one confirmed arrival", capture, ".event-list");

  const history = await session.desk.apiRead(desk, "events");
  assert.equal(history.status, 200);
  assert.deepEqual(history.body.events.map((entry) => entry.operation), [
    "UPDATE_OFFER", "CREATE_GROUP", "APPROVE_PLAN", "ACCEPT_REFERRAL", "DEPART_REFERRAL", "CONFIRM_ARRIVAL",
  ]);
  const final = await session.desk.apiRead(desk, "board");
  assert.equal(final.body.shelters.A.usablePlaces, 0);
  assert.equal(final.body.shelters.A.committedPlaces, 4);
  if (capture) {
    const arrival = await session.caretaker.evaluate(caretaker, () => window.arrivalReceipt);
    assert.ok(arrival?.requestId && arrival.requestId === history.body.events.at(-1).requestId,
      "The arrival response and event-history request IDs differ.");
    assert.equal(arrival.version, 6);
    assert.equal(arrival.replayed, false);
    writeFileSync(join(out, "handoff-trace.local.json"), JSON.stringify({
      run, arrivalRequestId: arrival.requestId,
    }) + "\n", { mode: 0o600 });
  }
  for (const [role, page] of Object.entries({ desk, volunteer, caretaker })) {
    await session[role].command("Page.reload", { ignoreCache: true }, page.sessionId);
    await session[role].text(page, "v6", ".sync-strip");
    assert.equal(await session[role].evaluate(page, () => location.hash), "");
  }
  await session.volunteer.text(volunteer, "Arrival confirmed", ".instruction");
  const result = { name, initialVersion: 0, finalVersion: 6, groupSize: 4, status: "ARRIVED",
    usableAtEnd: 0, eventCount: history.body.events.length, pollObservations: observations,
    refreshedAllThreeSessions: true, usedFreshFixture: true, recoveredLostReply: capture };
  await Promise.all([[session.desk, desk], [session.volunteer, volunteer], [session.caretaker, caretaker]]
    .map(([browser, page]) => browser.close(page)));
  return result;
}

async function refusal() {
  const spare = await session.caretaker.page("refusal", "caretaker-b", 360);
  const first = await session.desk.page("refusal", "coordinator-a");
  await session.desk.text(first, "4/8 people proposed", ".method-summary");
  const caretaker = await session.caretaker.page("refusal", "caretaker-a", 360);
  const volunteer = await session.volunteer.page("refusal", "volunteer-a", 360);
  const second = await session.desk.page("refusal", "coordinator-b");
  await session.desk.click(second, "Refresh");
  await session.desk.text(second, "4/8 people proposed", ".method-summary");
  // Retain one native, previously loaded preview for a repeatable delay test.
  // The app's write protections and AWS version check remain enabled.
  await session.desk.evaluate(second, () => {
    Object.defineProperty(document, "visibilityState", { value: "hidden" });
    const nativeFetch = window.fetch.bind(window);
    window.fetch = async (url, init) => {
      const response = await nativeFetch(url, init);
      if (String(url).endsWith("/plans/approve")) window.conflictStatus = response.status;
      return response;
    };
  });
  await session.desk.click(first, "Approve Raahat plan");
  await session.desk.text(first, "Reservation confirmed.");
  await session.desk.click(second, "Approve Raahat plan");
  await session.desk.text(second, "4 committed and 0 available.");
  await session.desk.text(second, "G4 still waiting.");
  assert.equal(await session.desk.evaluate(second, () => window.conflictStatus), 409);
  assert.equal((await session.desk.buttonState(second, "Approve Raahat plan")).disabled, true);
  await session.caretaker.click(caretaker, "Accept", "[data-case=F4]");
  await session.caretaker.text(caretaker, "Accept confirmed.");
  await session.volunteer.click(volunteer, "Refresh");
  await session.volunteer.text(volunteer, " · v2", ".sync-strip");
  await session.volunteer.evaluate(volunteer, () => {
    const picker = document.querySelector(".volunteer-case select");
    if (!picker) throw new Error("Expected the two-case picker.");
    picker.value = "F4";
    picker.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await session.volunteer.text(volunteer, "Request departure", ".instruction");
  await session.caretaker.click(caretaker, "Withdraw offer");
  await session.caretaker.click(caretaker, "Confirm withdrawal");
  await session.caretaker.text(caretaker, "Withdrawal confirmed.");
  await session.volunteer.text(volunteer, "Wait for confirmation", ".instruction");
  await session.desk.click(first, "Refresh");
  await session.desk.text(first, "No confirmed placement available");
  assert.equal(await session.volunteer.evaluate(volunteer, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  assert.equal((await session.desk.buttonState(first, "Approve Raahat plan")).disabled, true);
  const state = await session.desk.apiRead(first, "board");
  assert.equal(state.body.groups.P2.status, "ARRIVED");
  assert.equal(state.body.groups.F4.status, "OPEN");
  assert.equal(state.body.shelters.A.committedPlaces, 0);
  assert.equal(state.body.shelters.B.freshness, "STALE");
  await session.desk.close(first, second);
  await session.volunteer.close(volunteer);
  await session.caretaker.close(caretaker, spare);
  return { conflictHttp: 409, refreshedCommitted: 4, refreshedUsable: 0, pendingGroup: "G4",
    afterWithdrawal: "OPEN", expiredBackupExcluded: true, noDepartureOrAutomaticRanking: true, priorArrivalUnchanged: true };
}

let current;
try {
  for (const name of only === "refusal" ? [] : only ? [only] : ["handoff", "reset-one", "reset-two"]) {
    current = name;
    results.rehearsals.push(await handoff(name, name === "handoff" || Boolean(only)));
    console.log(`Hosted ${name} passed, including refresh and cross-role polling.`);
  }
  if (!only || only === "refusal") {
    current = "refusal";
    results.refusal = await refusal();
    console.log("Hosted stale approval and withdrawal refusal checks passed.");
  }
} catch (error) {
  results.failure = { scenario: current, error: error.name,
    checkpoint: error.message.startsWith("Timed out:") ? error.message : undefined };
  throw error;
} finally {
  results.checkedAtUtc = new Date().toISOString();
  writeFileSync(join(out, "browser-results.json"), JSON.stringify(results, null, 2) + "\n");
  for (const helper of Object.values(session)) helper.browser.kill();
}
