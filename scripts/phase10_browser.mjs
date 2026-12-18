/** Rehearse the staged winter-night scenarios against the deployed app. */
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { browserTrial } from "./browser_trial.mjs";

const [chrome, fixtureFile, api, out, ...selection] = process.argv.slice(2);
const fixture = JSON.parse(readFileSync(fixtureFile, "utf8"));
const roles = Object.fromEntries(["desk", "spare", "keeper", "volunteer"].map((role) =>
  [role, browserTrial({ chrome, fixture, api, out: join(out, role) })]));
const report = { fixtureVersion: fixture.fixtureVersion, environment: "Deployed app and AWS API, terminal-driven Chrome",
  checks: {}, frames: {} };
const family = "[data-case=F4]";
const approval = "Approve Raahat plan";
let openPages = [];
let activeScenario;

async function open(role, scenario, actor, width) {
  const browser = roles[role];
  const tab = await browser.page(scenario, actor, width);
  const page = { role, browser, tab };
  openPages.push(page);
  return page;
}

const text = (page, phrase, within) => page.browser.text(page.tab, phrase, within);
const click = (page, label, within) => page.browser.click(page.tab, label, within);
const evaluate = (page, code, ...args) => page.browser.evaluate(page.tab, code, ...args);
const until = (page, desc, code) => page.browser.until(page.tab, desc, code);
const statusOf = (page, label, within) => page.browser.buttonState(page.tab, label, within);
const version = (page, number) => text(page, ` · v${number}`, ".sync-strip");

async function read(page, path) {
  const response = await page.browser.apiRead(page.tab, path);
  assert.equal(response.status, 200);
  return response.body;
}

async function reload(page, number) {
  await page.browser.command("Page.reload", { ignoreCache: true }, page.tab.sessionId);
  await version(page, number);
  assert.equal(await evaluate(page, () => location.hash), "");
}

async function shot(page, clip, caption, focus) {
  if (activeScenario === "repeat") return;
  const frames = report.frames[clip] ??= [];
  const file = `${clip}-${String(frames.length + 1).padStart(2, "0")}.png`;
  await evaluate(page, (focus) => {
    const trace = document.querySelector(".trace");
    if (trace) trace.style.visibility = "hidden";
    window.scrollTo(0, 0);
    if (focus) document.querySelector(focus)?.scrollIntoView({ block: "center" });
  }, focus);
  await page.browser.capture(page.tab, file);
  frames.push({ file: `${page.role}/${file}`, caption, scenario: activeScenario });
}

async function fillNumber(page, selector, number) {
  await evaluate(page, (selector, number) => {
    const input = document.querySelector(selector);
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, String(number));
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, selector, number);
}

async function offer(page, number, confirm = false) {
  await click(page, "Update total");
  await fillNumber(page, 'input[type="number"]', number);
  await click(page, "Save offer");
  if (confirm) await click(page, "Confirm reduction");
  for (let attempt = 0; attempt < 3; attempt++) {
    const outcome = await until(page, "offer confirmation or pending retry", () => {
      if (document.querySelector(".notice.warning")?.textContent.includes("Action outcome unconfirmed")) return "retry";
      if (/Offer update confirmed|Original receipt recovered/.test(document.querySelector(".notice.info")?.textContent ?? "")) {
        return "confirmed";
      }
      return false;
    });
    if (outcome === "confirmed") return;
    if (attempt < 2) {
      await delay(1000);
      await click(page, "Retry original action");
    }
  }
  throw new Error("The original offer command was still pending after two retries.");
}

async function withdraw(page) {
  await click(page, "Withdraw offer");
  await click(page, "Confirm withdrawal");
  await text(page, "Withdrawal confirmed.");
}

async function selectF4(page) {
  await evaluate(page, () => {
    const picker = document.querySelector(".volunteer-case select");
    if (picker && picker.value !== "F4") {
      picker.value = "F4";
      picker.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
  await text(page, "Case F4", ".volunteer-case");
}

async function approve(page) {
  await click(page, approval);
  await text(page, "Reservation confirmed.");
}

function decision(plan) {
  return {
    placements: plan.assignments.map(({ groupId, shelterId, size }) => ({ groupId, shelterId, size })),
    pending: plan.pending.map(({ groupId, reason }) => ({ groupId, reason })),
    reasons: Object.fromEntries(Object.entries(plan.eligibility).map(([id, entries]) =>
      [id, Object.fromEntries(Object.entries(entries).map(([shelter, row]) => [shelter, row.reason]))])),
  };
}

async function observeApproval(page, behavior) {
  await evaluate(page, (behavior) => {
    const native = window.fetch.bind(window);
    window.rehearsalApprovals = [];
    window.fetch = async (url, init) => {
      if (!String(url).endsWith("/plans/approve") || init?.method !== "POST") return native(url, init);
      const entry = { body: init.body, key: init.headers["Idempotency-Key"] };
      window.rehearsalApprovals.push(entry);
      if (behavior === "delay" && window.rehearsalApprovals.length === 1) {
        await new Promise((resolve) => { window.releaseRehearsalApproval = resolve; });
      }
      const response = await native(url, init);
      entry.status = response.status;
      entry.receipt = await response.clone().json();
      if (behavior === "drop" && window.rehearsalApprovals.length === 1 && response.ok) {
        throw new TypeError("Simulated lost approval response");
      }
      return response;
    };
  }, behavior);
}

async function replayApproval(page, changed, newKey = false) {
  return evaluate(page, async (api, changed, newKey) => {
    const invite = JSON.parse(sessionStorage.getItem("raahat-invitation"));
    const original = window.rehearsalApprovals[0];
    const body = JSON.parse(original.body);
    if (changed) body.expectedVersion += 1;
    const key = newKey ? crypto.randomUUID() : original.key;
    for (const [retry, delay] of [350, 650, 1300, 2100].entries()) {
      await new Promise((resolve) => setTimeout(resolve, delay));
      try {
        const response = await fetch(`${api}/v1/runs/${invite.run}/plans/approve`, {
          method: "POST", body: changed ? JSON.stringify(body) : original.body,
          headers: { Authorization: "Bearer " + invite.token, "Content-Type": "application/json", "Idempotency-Key": key },
        });
        if (response.status === 429 || response.status >= 500) continue;
        const answer = await response.json();
        return { status: response.status, replayed: answer.replayed, code: answer.code, networkRetries: retry,
          originalMatches: answer.originalRequestId === original.receipt.requestId };
      } catch {
        // API Gateway throttling can surface as a fetch failure in browsers.
        // Preserve the exact same command and key across probe attempts.
      }
    }
    throw new Error("Approval receipt probe was unavailable after four attempts.");
  }, api, changed, newKey);
}

async function verifyConflict(winner, loser, pendingVersion) {
  await observeApproval(winner, "observe");
  await observeApproval(loser, "delay");
  await click(loser, approval);
  await until(loser, "second approval left the UI", () => Boolean(window.releaseRehearsalApproval));
  await approve(winner);
  await evaluate(loser, () => { window.releaseRehearsalApproval(); });
  await text(loser, "Review the refreshed case before confirming again.");
  await version(loser, pendingVersion + 1);
  assert.equal(await evaluate(loser, () => window.rehearsalApprovals[0].status), 409);
}

async function untouched() {
  const page = await open("spare", "untouched", "coordinator-a");
  const board = await read(page, "board");
  const history = await read(page, "events");
  assert.equal(board.version, 0);
  assert.equal(history.events.length, 0);
  assert.equal(board.shelters.A.offerStatus, "NONE");
  assert.deepEqual(Object.fromEntries(Object.entries(board.groups).map(([id, row]) => [id, row.status])),
    { F4: "OPEN", G4: "OPEN", P2: "ARRIVED" });
  return { version: 0, eventCount: 0, offerAtA: "NONE", remainedIsolated: true };
}

async function lastFourAndClosure(scenario = "last-four") {
  const a = await open("keeper", scenario, "caretaker-a", 360);
  await offer(a, 4);
  const winner = await open("desk", scenario, "coordinator-a");
  const loser = await open("spare", scenario, "coordinator-b");
  const initial = await read(winner, "board");
  const first = await read(winner, "plan");
  const second = await read(loser, "plan");
  assert.equal(first.fingerprint, second.fingerprint);
  assert.equal(first.version, second.version);
  assert.deepEqual(decision(first).placements, [{ groupId: "F4", shelterId: "A", size: 4 }]);
  assert.equal(initial.shelters.A.committedPlaces, 0);
  assert.equal(initial.shelters.A.usablePlaces, 4);
  await text(winner, "4/8 people proposed", ".method-summary");
  await text(loser, "4/8 people proposed", ".method-summary");
  await shot(winner, "last-four-places", "Coordinator A previews four places for F4", ".plan");
  await shot(loser, "last-four-places", "Coordinator B receives the same proposal and version", ".plan");
  await verifyConflict(winner, loser, first.version);
  await text(loser, "4 committed · 0 usable", "[data-board-site=A]");
  const conflictSummaryVisible = await evaluate(loser, () =>
    document.body.textContent.includes("4 committed and 0 available.") &&
    document.body.textContent.includes("G4 still waiting."));
  await shot(winner, "last-four-places", "AWS confirms one reservation", ".notice");
  await shot(loser, "last-four-places", "AWS rejects the stale approval and refreshes capacity", ".notice");
  const held = await read(winner, "board");
  const approvalHistory = (await read(winner, "events")).events.filter((event) => event.operation === "APPROVE_PLAN");
  const attempts = await evaluate(winner, () => window.rehearsalApprovals[0].receipt.requestId);
  assert.equal(approvalHistory.length, 1);
  assert.equal(approvalHistory[0].requestId, attempts);
  assert.equal(held.groups.F4.status, "HELD");
  assert.equal(held.groups.G4.status, "OPEN");
  assert.equal(held.groups.G4.createdAt, initial.groups.G4.createdAt);
  assert.deepEqual(held.groups.P2, initial.groups.P2);
  const oldRef = held.groups.F4.referral.referralId;
  await loser.browser.close(loser.tab);
  openPages = openPages.filter((page) => page !== loser);
  const directReplay = await replayApproval(winner, false);
  assert.equal(directReplay.status, 200);
  assert.ok(directReplay.replayed && directReplay.originalMatches);

  const requester = await open("volunteer", scenario, "volunteer-a", 360);
  await selectF4(requester);
  await version(a, 2);
  await click(a, "Accept", family);
  await text(a, "Accept confirmed.");
  await text(requester, "Request departure", ".instruction");
  await shot(requester, "shelter-closes", "F4 is accepted at A and has yet to depart", ".volunteer-case");
  await withdraw(a);
  await version(winner, 4);
  await text(winner, "No confirmed placement available");
  await text(winner, "Offer expired", ".eligibility");
  await text(winner, "No usable places", ".eligibility");
  await text(winner, "Case P2", "[data-testid=recovery-panel]");
  const refusalDecision = decision(await read(winner, "plan"));
  assert.deepEqual(refusalDecision.reasons.F4, { A: "OFFER_WITHDRAWN", B: "OFFER_EXPIRED", C: "INSUFFICIENT_PLACES" });
  await text(requester, "Wait for confirmation", ".instruction");
  assert.equal(await statusOf(requester, "Request departure"), null);
  await shot(winner, "shelter-closes", "A withdraws and no confirmed shelter fits F4", ".plan");
  await shot(winner, "shelter-closes", "F4 keeps its original wait and P2 remains at C", "[data-testid=recovery-panel]");
  const stalePreview = await replayApproval(winner, false, true);
  assert.equal(stalePreview.status, 409);
  assert.equal(stalePreview.code, "STALE_VERSION");
  const historical = await replayApproval(winner, false);
  assert.ok(historical.status === 200 && historical.replayed && historical.originalMatches);
  const refused = await read(winner, "board");
  assert.equal(refused.version, 4);
  assert.equal(refused.groups.F4.status, "OPEN");
  assert.equal(refused.shelters.A.committedPlaces, 0);
  const changedReplay = await replayApproval(winner, true);
  assert.equal(changedReplay.code, "KEY_REUSED");
  const b = await open("spare", scenario, "caretaker-b", 360);
  await offer(b, 4);
  await text(winner, "4/8 people proposed", ".method-summary");
  const replacement = await read(winner, "plan");
  assert.deepEqual(decision(replacement).placements, [{ groupId: "F4", shelterId: "B", size: 4 }]);
  const priorToApproval = await read(winner, "board");
  assert.equal(priorToApproval.shelters.B.committedPlaces, 0);
  await shot(winner, "shelter-closes", "A fresh four-place offer makes B eligible", ".allocation-sites");
  await approve(winner);
  await version(requester, 6);
  assert.equal(await statusOf(requester, "Request departure"), null);
  const staleAction = await evaluate(requester, async (api, oldRef) => {
    const invite = JSON.parse(sessionStorage.getItem("raahat-invitation"));
    const key = crypto.randomUUID();
    const command = { method: "POST", headers: { Authorization: "Bearer " + invite.token, "Content-Type": "application/json",
      "Idempotency-Key": key }, body: JSON.stringify({ action: "depart", expectedVersion: 6, referralId: oldRef }) };
    for (const delay of [350, 650, 1300, 2100]) {
      await new Promise((resolve) => setTimeout(resolve, delay));
      try {
        const response = await fetch(`${api}/v1/runs/${invite.run}/groups/F4/actions`, command);
        if (response.status !== 429 && response.status < 500) {
          return { status: response.status, code: (await response.json()).code };
        }
      } catch {
        // Keep the same idempotency key if the result was unavailable.
      }
    }
    throw new Error("Old referral probe was unavailable after four attempts.");
  }, api, oldRef);
  assert.deepEqual(staleAction, { status: 409, code: "REFERRAL_CHANGED" });
  await version(b, 6);
  await click(b, "Accept", family);
  await text(b, "Accept confirmed.");
  await text(requester, "Request departure", ".instruction");
  await click(requester, "Request departure");
  await text(requester, "Proceed together to Shelter B", "[data-testid=travel]");
  await shot(requester, "shelter-closes", "B accepts and the server confirms departure", ".volunteer-case");
  await version(b, 8);
  await click(b, "Confirm arrival", family);
  await text(b, "Confirm arrival confirmed.");
  for (const page of [winner, requester, a, b]) await reload(page, 9);
  await selectF4(requester);
  await text(requester, "Arrival confirmed", ".instruction");
  await shot(requester, "shelter-closes", "F4 arrives at B after a separate acceptance", ".volunteer-case");
  const final = await read(winner, "board");
  const events = (await read(winner, "events")).events;
  assert.equal(final.groups.F4.status, "ARRIVED");
  assert.equal(final.groups.F4.referral.shelterId, "B");
  assert.notEqual(final.groups.F4.referral.referralId, oldRef);
  assert.deepEqual(final.groups.P2, initial.groups.P2);
  for (const id of ["F4", "G4"]) assert.equal(final.groups[id].createdAt, initial.groups[id].createdAt);
  assert.equal(final.groups.G4.status, "OPEN");
  assert.equal(final.shelters.A.committedPlaces, 0);
  assert.equal(final.shelters.B.committedPlaces, 4);
  assert.equal(events.filter((event) => event.operation === "APPROVE_PLAN").length, 2);
  assert.equal(events.filter((event) => event.operation === "CONFIRM_ARRIVAL").length, 1);
  return { initialDecision: decision(first), refusalDecision, replacementDecision: decision(replacement),
    samePreviewVersion: first.version, sameFingerprint: true,
    staleApprovalHttp: 409, committedAfterFirstApproval: 4, conflictSummaryVisible, firstEventMatchedApprovalRequest: true,
    exactReplayHttp: 200, changedKeyPayloadHttp: 409, oldPreviewUnderNewKeyHttp: 409,
    historicalApprovalAfterWithdrawal: true,
    receiptProbeNetworkRetries: [directReplay, changedReplay, stalePreview, historical]
      .reduce((total, row) => total + row.networkRetries, 0),
    oldReferralHttp: 409, originalWaitPreserved: true,
    final: { version: 9, status: "ARRIVED", shelter: "B", attempts: 2, newArrivals: 1, p2Unchanged: true } };
}

async function alternate() {
  const a = await open("keeper", "alternate", "caretaker-a", 360);
  await offer(a, 4);
  const planner = await open("desk", "alternate", "coordinator-a");
  const requester = await open("volunteer", "alternate", "volunteer-a", 360);
  const initial = decision(await read(planner, "plan"));
  const before = await read(planner, "board");
  await approve(planner);
  await version(a, 2);
  await click(a, "Accept", family);
  await text(a, "Accept confirmed.");
  await selectF4(requester);
  await text(requester, "Request departure", ".instruction");
  await click(requester, "Request departure");
  await text(requester, "Proceed together to Shelter A", "[data-testid=travel]");
  await shot(requester, "already-travelling", "Alternate test · F4 is already travelling to A", ".volunteer-case");
  await version(a, 4);
  await withdraw(a);
  await text(requester, "Wait for the coordinator", ".instruction");
  const b = await open("spare", "alternate", "caretaker-b", 360);
  await offer(b, 4);
  await version(planner, 6);
  await text(planner, "Manual review", "[data-testid=recovery-panel]");
  await shot(planner, "already-travelling", "A withdraws while F4 is travelling. Four places remain committed", "[data-testid=recovery-panel]");
  const final = await read(planner, "board");
  const preview = await read(planner, "plan");
  assert.equal(final.groups.F4.status, "REVIEW");
  assert.equal(final.groups.F4.referral.shelterId, "A");
  assert.equal(final.shelters.A.committedPlaces, 4);
  assert.deepEqual(final.groups.P2, before.groups.P2);
  assert.ok(preview.assignments.every((row) => row.groupId !== "F4"));
  assert.equal(await statusOf(b, "Confirm arrival", family), null);
  assert.ok((await statusOf(a, "Confirm arrival", family)) !== null);
  assert.equal(await evaluate(requester, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  return { initialDecision: initial, status: "REVIEW", committedAtA: 4, p2Unchanged: true,
    laterOfferDidNotMoveF4: true, onlyCaretakerAHasArrivalAction: true };
}

async function lostReply() {
  const a = await open("keeper", "lost-reply", "caretaker-a", 360);
  await offer(a, 4);
  const planner = await open("desk", "lost-reply", "coordinator-a");
  await observeApproval(planner, "drop");
  await click(planner, approval);
  await text(planner, "Action outcome unconfirmed.");
  await shot(planner, "lost-approval-reply", "Simulated lost reply after AWS commits the approval", ".notice.warning");
  await click(planner, "Retry original action");
  await text(planner, "Original receipt recovered.");
  await shot(planner, "lost-approval-reply", "Retry returns the original receipt", ".notice");
  assert.equal(await evaluate(planner, () => {
    const [first, retry] = window.rehearsalApprovals;
    return window.rehearsalApprovals.length === 2 && first.key === retry.key && first.body === retry.body &&
      retry.receipt.replayed && retry.receipt.originalRequestId === first.receipt.requestId;
  }), true);
  const board = await read(planner, "board");
  const events = (await read(planner, "events")).events;
  assert.equal(board.version, 2);
  assert.equal(board.shelters.A.committedPlaces, 4);
  assert.deepEqual(events.map((event) => event.operation), ["UPDATE_OFFER", "APPROVE_PLAN"]);
  return { droppedSuccessfulReplyInBrowser: true, originalReceiptRecovered: true,
    version: 2, approvals: 1, committed: 4 };
}

async function staleBatch() {
  const a = await open("keeper", "stale-batch", "caretaker-a", 360);
  await offer(a, 4);
  const b = await open("spare", "stale-batch", "caretaker-b", 360);
  await offer(b, 4);
  const planner = await open("desk", "stale-batch", "coordinator-a");
  const before = await read(planner, "board");
  const preview = await read(planner, "plan");
  assert.deepEqual(preview.assignments.map((row) => row.shelterId).sort(), ["A", "B"]);
  await observeApproval(planner, "delay");
  await click(planner, approval);
  await until(planner, "batch leaves the UI", () => Boolean(window.releaseRehearsalApproval));
  await version(a, 2);
  await withdraw(a);
  await evaluate(planner, () => { window.releaseRehearsalApproval(); });
  await text(planner, "Review the refreshed case before confirming again.");
  assert.equal(await evaluate(planner, () => window.rehearsalApprovals[0].status), 409);
  const latest = await read(planner, "board");
  const fresh = await read(planner, "plan");
  assert.equal(latest.groups.F4.status, "OPEN");
  assert.equal(latest.groups.G4.status, "OPEN");
  assert.equal(latest.shelters.B.usablePlaces, 4);
  assert.deepEqual(latest.groups.P2, before.groups.P2);
  assert.deepEqual(decision(fresh).placements, [{ groupId: "F4", size: 4, shelterId: "B" }]);
  assert.equal((await read(planner, "events")).events.filter((event) => event.operation === "APPROVE_PLAN").length, 0);
  return { staleBatchHttp: 409, originalProposals: 2, obsoleteHoldsWritten: 0,
    freshProposal: decision(fresh).placements, p2Unchanged: true };
}

async function setupComparison(name, aTotal, bTotal) {
  const a = await open("keeper", name, "caretaker-a", 360);
  await offer(a, aTotal);
  const b = await open("spare", name, "caretaker-b", 360);
  await offer(b, bTotal);
  await a.browser.close(a.tab);
  await b.browser.close(b.tab);
  openPages = openPages.filter((page) => page !== a && page !== b);
}

async function comparison(name, aTotal, bTotal, expected) {
  await setupComparison(name, aTotal, bTotal);
  const planner = await open("desk", name, "coordinator-a");
  const apiPlan = await read(planner, "plan");
  const methods = { raahat: "Raahat", nearestFirst: "Nearest first", bestFit: "Best fit" };
  for (const [method, label] of Object.entries(methods)) {
    await click(planner, label, ".method-options");
    const section = apiPlan.comparisons[method];
    assert.equal(section.peopleProposed, expected[method]);
    await text(planner, `${section.peopleProposed}/${section.peopleRequested}`, ".method-summary");
    const rendered = await evaluate(planner, () => Object.fromEntries(
      [...document.querySelectorAll(".allocation-site")].map((site) => [site.dataset.site,
        [...site.querySelectorAll("[data-segment]")].map((row) => [row.dataset.segment, Number(row.dataset.places)])])));
    for (const [id, rest] of Object.entries(section.sites)) {
      const expectedSegments = [["committed", rest.committedPlaces], ...rest.proposedGroups.map(({ groupId, size }) =>
        [groupId, size]), ["free", rest.freeRemainder]].filter(([, size]) => size > 0);
      assert.deepEqual(rendered[id], expectedSegments);
    }
    assert.equal((await statusOf(planner, approval)).disabled, method !== "raahat");
    if (name === "families") {
      await shot(planner, "families-first", `${label} proposes ${section.peopleProposed} of 15 places`, ".allocation-sites");
    } else if (method === "bestFit") {
      await shot(planner, "nine-person-counterexample", "Best fit ties Raahat on the nine-person batch", ".allocation-sites");
    }
  }
  const current = await read(planner, "board");
  const plan = await read(planner, "plan");
  assert.equal(current.version, 2);
  assert.equal(plan.fingerprint, apiPlan.fingerprint);
  const names = (await read(planner, "events")).events.map((event) => event.operation);
  assert.deepEqual(names, ["UPDATE_OFFER", "UPDATE_OFFER"]);
  if (name === "families") {
    const groups = apiPlan.comparisons.raahat.assignments.map((row) => row.groupId).sort();
    assert.deepEqual(groups, ["H3a", "H3b", "H4", "H5"]);
    for (const method of ["nearestFirst", "bestFit"]) {
      const sites = apiPlan.comparisons[method].sites;
      assert.deepEqual([sites.A.freeRemainder, sites.B.freeRemainder], [2, 1]);
    }
  }
  return { totals: expected, allSegmentsMatched: true, switchesWereReadOnly: true };
}

async function twoWaves() {
  await setupComparison("waves", 7, 8);
  const planner = await open("desk", "waves", "coordinator-a");
  const template = await read(planner, "board");
  assert.deepEqual(Object.keys(template.groups), ["H5"]);
  const first = await read(planner, "plan");
  assert.deepEqual(decision(first).placements, [{ groupId: "H5", shelterId: "A", size: 5 }]);
  await approve(planner);
  await shot(planner, "families-first", "Two waves: the first five places are already reserved at A", "[data-board-site=A]");
  const requester = await open("volunteer", "waves", "volunteer-a", 360);
  await evaluate(requester, () => {
    const landmark = document.querySelector("form select");
    landmark.value = "market-square";
    landmark.dispatchEvent(new Event("change", { bubbles: true }));
  });
  for (const [index, size] of [4, 3, 3].entries()) {
    await version(requester, 3 + index);
    await fillNumber(requester, 'form input[type="number"]', size);
    await click(requester, "Create request");
    for (let attempt = 0; attempt < 3; attempt++) {
      const next = await until(requester, "new request outcome", () => {
        if (document.querySelector(".notice.warning")?.textContent.includes("Action outcome unconfirmed")) return "retry";
        if (/Request confirmed|Original receipt recovered/.test(document.querySelector(".notice.info")?.textContent ?? "") &&
            !document.querySelector(".notice.warning")) return "confirmed";
        return false;
      });
      if (next === "confirmed") break;
      await delay(1000);
      await click(requester, "Retry original action");
    }
    await version(requester, 4 + index);
    await delay(1000);
  }
  await text(planner, "7/10 people proposed", ".method-summary");
  const final = await read(planner, "board");
  const later = await read(planner, "plan");
  assert.equal(final.groups.H5.referral.shelterId, "A");
  assert.equal(final.groups.H5.status, "HELD");
  assert.equal(final.shelters.A.committedPlaces, 5);
  assert.equal(later.comparisons.raahat.peopleProposed, 7);
  assert.deepEqual(Object.entries(final.groups).filter(([key]) => key !== "H5")
    .map(([, row]) => row.size).sort(), [3, 3, 4]);
  assert.equal(later.comparisons.raahat.assignments.every((row) => row.shelterId === "B" && row.distanceMetres === 500), true);
  await shot(planner, "families-first", "Later requests add seven proposals. Coverage reaches 12 of 15", ".allocation-sites");
  return { firstCommittedAtA: 5, laterProposed: 7, distinctPeopleCovered: 12, futureGroupsWereAbsentAtFirstDecision: true };
}

async function fairness() {
  const a = await open("keeper", "fairness", "caretaker-a", 360);
  await offer(a, 4);
  const planner = await open("desk", "fairness", "coordinator-a");
  await text(planner, "Case F4 is still waiting", "[data-testid=fairness]");
  await text(planner, "serves 2 newer groups", "[data-testid=fairness]");
  await shot(planner, "fairness-warning", "A 20-minute wait is visible beside the two-group trade-off", "[data-testid=fairness]");
  const plan = await read(planner, "plan");
  const old = plan.pending.find((row) => row.groupId === "F4");
  assert.ok(old.waitSeconds >= 1200);
  assert.equal(old.verifiedTradeOff.peopleInEitherOption, 4);
  assert.deepEqual(old.verifiedTradeOff.newerGroupIds, ["P2a", "P2b"]);
  assert.equal((await read(planner, "board")).version, 1);
  return { observedWaitSeconds: old.waitSeconds, samePeopleInEitherChoice: 4, warnedAbout: "F4", decisionCommitted: false };
}

async function walkIn() {
  const a = await open("keeper", "walk-in", "caretaker-a", 360);
  const planner = await open("desk", "walk-in", "coordinator-a");
  const before = await read(planner, "board");
  await shot(a, "walk-in", "Independent test: F4 is travelling with four places committed", family);
  await offer(a, 3, true);
  await text(a, "Shortfall of 1");
  await text(planner, "Protected places exceed the new offer", "[data-testid=recovery-panel]");
  await shot(a, "walk-in", "The new total is three. Four remain committed during manual review", ".site-metrics");
  const latest = await read(planner, "board");
  assert.equal(latest.groups.F4.status, "REVIEW");
  assert.equal(latest.shelters.A.shortfallPlaces, 1);
  assert.equal(latest.shelters.A.committedPlaces, 4);
  assert.deepEqual(latest.groups.P2, before.groups.P2);
  return { status: "REVIEW", site: "A", committed: 4, shortfall: 1, p2Unchanged: true };
}

const scenarios = {
  "last-four": lastFourAndClosure, repeat: () => lastFourAndClosure("repeat"), alternate,
  "lost-reply": lostReply, "stale-batch": staleBatch,
  families: () => comparison("families", 7, 8, { raahat: 15, nearestFirst: 12, bestFit: 12 }),
  waves: twoWaves, nine: () => comparison("nine", 4, 2, { raahat: 9, nearestFirst: 5, bestFit: 9 }),
  fairness, "walk-in": walkIn, untouched,
};
let failures = 0;
try {
  for (const [name, action] of Object.entries(scenarios)) {
    if (selection.length && !selection.includes(name)) continue;
    activeScenario = name;
    try {
      report.checks[name] = { ...await action(), passed: true };
      console.log(`${name}: PASS`);
    } catch (error) {
      failures += 1;
      report.checks[name] = { passed: false, failure: error.name, checkpoint: /^Timed out:/.test(error.message) ?
        error.message : undefined };
      console.error(`${name}: ${error.message}`);
    } finally {
      await Promise.allSettled(openPages.map((page) => page.browser.close(page.tab)));
      openPages = [];
      report.checkedAtUtc = new Date().toISOString();
      writeFileSync(join(out, "browser-results.json"), JSON.stringify(report, null, 2) + "\n");
    }
  }
  if (report.checks["last-four"]?.passed && report.checks.alternate?.passed) {
    assert.deepEqual(report.checks["last-four"].initialDecision, report.checks.alternate.initialDecision);
    report.samePrefixBeforeDifferentClosures = true;
  }
  if (report.checks["last-four"]?.passed && report.checks.repeat?.passed) {
    for (const check of ["initialDecision", "refusalDecision", "replacementDecision", "final"]) {
      assert.deepEqual(report.checks["last-four"][check], report.checks.repeat[check]);
    }
    report.orderedReplayMatched = true;
  }
} finally {
  writeFileSync(join(out, "browser-results.json"), JSON.stringify(report, null, 2) + "\n");
  for (const browser of Object.values(roles)) browser.browser.kill();
}
process.exitCode = Number(Boolean(failures));
