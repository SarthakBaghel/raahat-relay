/** Exercise Phase 9 on the deployed site using Chrome DevTools over the terminal. */
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { browserTrial } from "./browser_trial.mjs";

const [chrome, fixtureFile, api, out, ...selected] = process.argv.slice(2);
const fixture = JSON.parse(readFileSync(fixtureFile, "utf8"));
const options = { chrome, fixture, api };
const desk = browserTrial({ ...options, out: join(out, "desk") });
const keeper = browserTrial({ ...options, out: join(out, "keeper") });
const volunteer = browserTrial({ ...options, out: join(out, "volunteer") });
const spare = browserTrial({ ...options, out: join(out, "spare") });
const family = "[data-case=F4]";
const result = { environment: "Hosted site and AWS API, terminal-driven Chrome", checks: {} };

async function version(browser, page, number) {
  await browser.text(page, ` · v${number}`, ".sync-strip");
}

function setOffline(browser, page, offline) {
  return browser.command("Network.emulateNetworkConditions",
    { offline, latency: 0, downloadThroughput: -1, uploadThroughput: -1 }, page.sessionId);
}

async function withdraw(browser, page) {
  await browser.click(page, "Withdraw offer");
  await browser.click(page, "Confirm withdrawal");
  await browser.text(page, "Withdrawal confirmed.");
}

async function offerConfirmed(browser, page) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const outcome = await browser.until(page, "offer confirmed or eligible for original-action retry", () => {
      if (document.querySelector(".notice.warning")?.textContent.includes("Action outcome unconfirmed")) return "retry";
      if (/Offer update confirmed|Original receipt recovered/.test(document.querySelector(".notice.info")?.textContent ?? "")) {
        return "confirmed";
      }
      return false;
    });
    if (outcome === "confirmed") return;
    if (attempt < 2) {
      await delay(1000);
      await browser.click(page, "Retry original action");
    }
  }
  throw new Error("The original offer command was still pending after two retries.");
}

async function total(browser, page, value, confirm) {
  await browser.click(page, "Update total");
  await browser.evaluate(page, (value) => {
    const input = document.querySelector('input[type="number"]');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, String(value));
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, value);
  await browser.click(page, "Save offer");
  if (confirm) await browser.click(page, "Confirm reduction");
  await offerConfirmed(browser, page);
}

async function expiry() {
  const planner = await desk.page("expiry", "coordinator-a");
  const shelter = await keeper.page("expiry", "caretaker-a", 360);
  const before = (await desk.apiRead(planner, "board")).body;
  assert.equal(before.version, 0);
  assert.equal(before.groups.F4.status, "HELD", "The test fixture expired before the initial browser view.");
  await desk.evaluate(planner, () => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
  });
  await keeper.text(shelter, " · v0", ".sync-strip");
  await keeper.text(shelter, "No active referrals at this site.", "body", 26000);
  const projected = (await keeper.apiRead(shelter, "board")).body;
  assert.ok(projected.expiryCleanupPending && projected.version === 0);
  await desk.evaluate(planner, () => {
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await version(desk, planner, 1);
  await desk.text(planner, "Expiry reconciliation confirmed.");
  await desk.text(planner, "Hold expired", "[data-testid=recovery-panel]");
  await desk.text(planner, "Case P2", "[data-testid=recovery-panel]");
  const current = (await desk.apiRead(planner, "board")).body;
  const history = (await desk.apiRead(planner, "events")).body.events;
  assert.deepEqual(history.map((event) => event.operation), ["RECONCILE_EXPIRY"]);
  assert.deepEqual(history[0].changes.map((change) => change.groupId).sort(), ["F3", "F4"]);
  assert.deepEqual(current.groups.P2, before.groups.P2);
  assert.equal(current.groups.F4.createdAt, before.groups.F4.createdAt);
  assert.equal(current.shelters.A.usablePlaces, 7);
  assert.equal(current.expiryCleanupPending, false);
  await desk.close(planner);
  await keeper.close(shelter);
  return { automaticVersion: 1, beforeVisibilityVersion: 0, events: 1, released: ["F3", "F4"],
    originalWaitPreserved: true, p2Unchanged: true };
}

async function conflict() {
  const requester = await volunteer.page("conflict", "volunteer-a", 360);
  const shelter = await keeper.page("conflict", "caretaker-a", 360);
  const planner = await desk.page("conflict", "coordinator-a");
  await keeper.evaluate(shelter, () => {
    const native = window.fetch.bind(window);
    window.fetch = async (url, init) => {
      if (String(url).endsWith("/offer") && JSON.parse(init?.body ?? "{}").action === "withdraw") {
        await new Promise((resolve) => { window.releaseWithdrawal = resolve; });
        const reply = await native(url, init);
        window.withdrawalStatus = reply.status;
        return reply;
      }
      return native(url, init);
    };
  });
  await keeper.click(shelter, "Withdraw offer");
  await keeper.click(shelter, "Confirm withdrawal");
  await keeper.until(shelter, "withdrawal request waiting", () => Boolean(window.releaseWithdrawal));
  await volunteer.click(requester, "Request departure");
  await volunteer.text(requester, "Proceed together", "[data-testid=travel]");
  await keeper.evaluate(shelter, () => { window.releaseWithdrawal(); });
  await keeper.text(shelter, "Withdrawal unresolved", "[data-testid=unresolved-offer]");
  assert.equal(await keeper.evaluate(shelter, () => window.withdrawalStatus), 409);
  await keeper.command("Page.reload", { ignoreCache: true }, shelter.sessionId);
  await version(keeper, shelter, 1);
  await keeper.text(shelter, "Withdrawal unresolved", "[data-testid=unresolved-offer]");
  await keeper.text(shelter, "4 committed", "[data-testid=unresolved-offer]");
  assert.equal(await keeper.buttonState(shelter, "Confirm withdrawal"), null);
  await setOffline(keeper, shelter, true);
  await keeper.text(shelter, "Offline. Wait for confirmation");
  await keeper.text(shelter, "Withdrawal unresolved", "[data-testid=unresolved-offer]");
  assert.equal((await keeper.buttonState(shelter, "Review latest offer for withdrawal")).disabled, true);
  await setOffline(keeper, shelter, false);
  await keeper.evaluate(shelter, () => {
    const native = window.fetch.bind(window);
    window.recoveryWithdrawals = [];
    window.fetch = async (url, init) => {
      const reply = await native(url, init);
      if (String(url).endsWith("/offer") && JSON.parse(init?.body ?? "{}").action === "withdraw" && reply.ok) {
        window.recoveryWithdrawals.push({ body: init.body, key: init.headers["Idempotency-Key"],
          receipt: await reply.clone().json() });
        if (window.recoveryWithdrawals.length === 1) throw new TypeError("Simulated lost withdrawal response");
      }
      return reply;
    };
  });
  await keeper.click(shelter, "Review latest offer for withdrawal");
  await keeper.click(shelter, "Confirm withdrawal");
  await keeper.text(shelter, "Action outcome unconfirmed.");
  await keeper.click(shelter, "Retry original action");
  await keeper.text(shelter, "Original receipt recovered.");
  assert.equal(await keeper.evaluate(shelter, () => {
    const [original, retry] = window.recoveryWithdrawals;
    return window.recoveryWithdrawals.length === 2 && original.body === retry.body && original.key === retry.key &&
      retry.receipt.replayed && retry.receipt.originalRequestId === original.receipt.requestId;
  }), true);
  assert.equal(await keeper.evaluate(shelter, () => Boolean(document.querySelector("[data-testid=unresolved-offer]"))), false);
  await volunteer.text(requester, "Wait for the coordinator", ".instruction");
  assert.equal(await volunteer.evaluate(requester, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await desk.text(planner, "Offer withdrawn", "[data-testid=recovery-panel]");
  await desk.text(planner, "Case P2", "[data-testid=recovery-panel]");
  const after = (await desk.apiRead(planner, "board")).body;
  assert.equal(after.groups.F4.status, "REVIEW");
  assert.equal(after.groups.F4.referral.shelterId, "A");
  assert.equal(after.shelters.A.committedPlaces, 4);
  const history = (await desk.apiRead(planner, "events")).body.events;
  assert.deepEqual(history.map((event) => event.operation), ["DEPART_REFERRAL", "WITHDRAW_OFFER"]);
  await Promise.all([desk.close(planner), keeper.close(shelter), volunteer.close(requester)]);
  return { conflictHttp: 409, unresolvedSurvivedReload: true, unresolvedPreservedOffline: true, explicitReconfirmation: true,
    finalStatus: "REVIEW", committedPlaces: 4, lostWithdrawalReceiptReplayed: true, withdrawalEvents: 1 };
}

async function reductionConflict() {
  const requester = await volunteer.page("reduction-conflict", "volunteer-a", 360);
  const shelter = await keeper.page("reduction-conflict", "caretaker-a", 360);
  const colleague = await spare.page("reduction-conflict", "caretaker-a", 360);
  await keeper.evaluate(shelter, () => {
    const native = window.fetch.bind(window);
    let delayed = false;
    window.fetch = async (url, init) => {
      if (!delayed && String(url).endsWith("/offer") && JSON.parse(init?.body ?? "{}").offeredTotal === 3) {
        delayed = true;
        await new Promise((resolve) => { window.releaseReduction = resolve; });
        const response = await native(url, init);
        window.reductionStatus = response.status;
        return response;
      }
      return native(url, init);
    };
  });
  await keeper.click(shelter, "Update total");
  await keeper.evaluate(shelter, () => {
    const input = document.querySelector('input[type="number"]');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "3");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await keeper.click(shelter, "Save offer");
  await keeper.click(shelter, "Confirm reduction");
  await keeper.until(shelter, "reduction request waiting", () => Boolean(window.releaseReduction));
  await volunteer.click(requester, "Request departure");
  await volunteer.text(requester, "Proceed together", "[data-testid=travel]");
  await keeper.evaluate(shelter, () => { window.releaseReduction(); });
  await keeper.text(shelter, "Offer change unresolved", "[data-testid=unresolved-offer]");
  assert.equal(await keeper.evaluate(shelter, () => window.reductionStatus), 409);
  await version(spare, colleague, 1);
  await total(spare, colleague, 4);
  await keeper.text(shelter, "The targeted offer was replaced.", "[data-testid=unresolved-offer]");
  const before = (await keeper.apiRead(shelter, "board")).body;
  assert.equal(before.shelters.A.offeredTotal, 4);
  assert.equal(before.groups.F4.status, "IN_TRANSIT");
  await keeper.click(shelter, "Review latest offer total");
  assert.equal(await keeper.evaluate(shelter, () => document.querySelector('input[type="number"]').value), "3");
  await keeper.click(shelter, "Save offer");
  await keeper.click(shelter, "Confirm reduction");
  await offerConfirmed(keeper, shelter);
  await keeper.text(shelter, "Shortfall of 1");
  const after = (await keeper.apiRead(shelter, "board")).body;
  assert.equal(after.version, 3);
  assert.equal(after.groups.F4.status, "REVIEW");
  assert.equal(after.shelters.A.committedPlaces, 4);
  await Promise.all([keeper.close(shelter), spare.close(colleague), volunteer.close(requester)]);
  return { conflictHttp: 409, offerReplacedBeforeReview: true, draftRetained: true,
    explicitReconfirmation: true, committedPlaces: 4, shortfall: 1 };
}

async function refusal() {
  const requester = await volunteer.page("refusal", "volunteer-a", 360);
  const a = await keeper.page("refusal", "caretaker-a", 360);
  const b = await spare.page("refusal", "caretaker-b", 360);
  const planner = await desk.page("refusal", "coordinator-a");
  const initial = (await desk.apiRead(planner, "board")).body;
  await withdraw(keeper, a);
  await version(desk, planner, 1);
  await desk.text(planner, "No confirmed placement available");
  await desk.text(planner, "Offer withdrawn", ".eligibility");
  await desk.text(planner, "Offer expired", ".eligibility");
  await desk.text(planner, "No usable places", ".eligibility");
  await volunteer.text(requester, "Wait for confirmation", ".instruction");
  assert.equal(await volunteer.buttonState(requester, "Request departure"), null);
  await desk.command("Page.reload", { ignoreCache: true }, planner.sessionId);
  await desk.text(planner, "Original request", "[data-testid=recovery-panel]");
  await desk.text(planner, "Offer expired", ".eligibility");
  const reopened = (await desk.apiRead(planner, "board")).body;
  assert.equal(reopened.groups.F4.createdAt, initial.groups.F4.createdAt);
  assert.deepEqual(reopened.groups.P2, initial.groups.P2);
  await version(spare, b, 1);
  await total(spare, b, 3);
  await version(desk, planner, 2);
  await desk.text(planner, "Too few places together", ".eligibility");
  assert.equal((await desk.buttonState(planner, "Approve Raahat plan")).disabled, true);
  await total(spare, b, 4);
  await desk.text(planner, "4/4 people proposed", ".method-summary");
  await desk.click(planner, "Approve Raahat plan");
  await desk.text(planner, "Reservation confirmed.");
  await version(volunteer, requester, 4);
  assert.equal(await volunteer.buttonState(requester, "Request departure"), null);
  await version(spare, b, 4);
  await spare.click(b, "Accept", family);
  await spare.text(b, "Accept confirmed.");
  await volunteer.text(requester, "Request departure", ".instruction");
  await Promise.all([desk.close(planner), keeper.close(a), spare.close(b), volunteer.close(requester)]);
  return { originalWaitPreserved: true, reasonsPersistedAfterRefresh: true, p2Unchanged: true,
    inadequateOfferRejected: true, freshApprovalAndAcceptanceRequired: true };
}

async function walkIn() {
  const requester = await volunteer.page("walk-in", "volunteer-a", 360);
  const shelter = await keeper.page("walk-in", "caretaker-a", 360);
  const planner = await desk.page("walk-in", "coordinator-a");
  await volunteer.text(requester, "Proceed together", "[data-testid=travel]");
  await total(keeper, shelter, 3, true);
  await keeper.text(shelter, "Shortfall of 1");
  await desk.text(planner, "Protected places exceed the new offer", "[data-testid=recovery-panel]");
  await volunteer.text(requester, "Wait for the coordinator", ".instruction");
  const current = (await desk.apiRead(planner, "board")).body;
  assert.equal(current.groups.F4.referral.shelterId, "A");
  assert.equal(current.shelters.A.committedPlaces, 4);
  assert.equal(current.shelters.A.usablePlaces, 0);
  await Promise.all([desk.close(planner), keeper.close(shelter), volunteer.close(requester)]);
  return { status: "REVIEW", committedPlaces: 4, shortfall: 1, redirected: false };
}

async function degradedService() {
  const requester = await volunteer.page("walk-in", "volunteer-a", 360);
  const shelter = await keeper.page("walk-in", "caretaker-a", 360);
  const planner = await desk.page("walk-in", "coordinator-a");
  const roles = [[volunteer, requester], [keeper, shelter], [desk, planner]];
  await volunteer.text(requester, "Proceed together", "[data-testid=travel]");
  await desk.text(planner, "Delhi shelter directory");
  const canWrite = (label) => [...document.querySelectorAll("button")]
    .some((button) => button.textContent.trim() === label && !button.disabled);
  await desk.until(planner, "online coordinator request button enabled", canWrite, ["Create request"]);
  await keeper.until(shelter, "online caretaker offer button enabled", canWrite, ["Update total"]);
  await Promise.all(roles.map(([browser, page]) => setOffline(browser, page, true)));
  await Promise.all(roles.map(([browser, page]) => browser.text(page, "Offline. Wait for confirmation")));
  await volunteer.until(requester, "offline directions hidden", () => !document.querySelector("[data-testid=travel]"));
  assert.equal((await keeper.buttonState(shelter, "Update total")).disabled, true);
  assert.equal((await desk.buttonState(planner, "Create request")).disabled, true);
  await desk.text(planner, "Last known board · v0", ".sync-strip");
  await desk.text(planner, "Current availability unknown.");
  await desk.text(planner, "Observation ·");
  await Promise.all(roles.map(([browser, page]) => setOffline(browser, page, false)));
  await volunteer.text(requester, "Proceed together", "[data-testid=travel]");
  await desk.text(planner, "Synced to AWS · v0", ".sync-strip");
  const board = await desk.apiRead(planner, "board");
  assert.equal(board.body.version, 0);
  assert.equal((await desk.apiRead(planner, "events")).body.events.length, 0);
  await Promise.all(roles.map(([browser, page]) => browser.close(page)));
  return { directionsHiddenOffline: true, caretakerWritesDisabled: true, coordinatorWritesDisabled: true,
    datedDirectoryKeptVisible: true, directionsReturnedWithSuccessfulRefresh: true, offlineEvents: 0 };
}

async function lostAcceptance() {
  const first = await keeper.page("lost-acceptance", "caretaker-a", 360);
  const second = await spare.page("lost-acceptance", "caretaker-a", 360);
  const requester = await volunteer.page("lost-acceptance", "volunteer-a", 360);
  await keeper.evaluate(first, () => {
    const native = window.fetch.bind(window);
    window.phaseNineAccept = [];
    window.fetch = async (url, init) => {
      const reply = await native(url, init);
      if (String(url).endsWith("/actions") && JSON.parse(init?.body ?? "{}").action === "accept" && reply.ok) {
        window.phaseNineAccept.push({ body: init.body, key: init.headers["Idempotency-Key"], reply: await reply.clone().json() });
        if (window.phaseNineAccept.length === 1) throw new TypeError("Simulated lost acceptance response");
      }
      return reply;
    };
  });
  await keeper.click(first, "Accept", family);
  await keeper.text(first, "Action outcome unconfirmed.");
  await version(spare, second, 1);
  const oldBoard = (await spare.apiRead(second, "board")).body;
  await withdraw(spare, second);
  await keeper.click(first, "Retry original action");
  await keeper.text(first, "Original receipt recovered.");
  await version(keeper, first, 2);
  await version(volunteer, requester, 2);
  await volunteer.text(requester, "Wait for confirmation", ".instruction");
  assert.equal(await volunteer.buttonState(requester, "Request departure"), null);
  assert.equal(await keeper.evaluate(first, () => {
    const [accepted, retried] = window.phaseNineAccept;
    return window.phaseNineAccept.length === 2 && accepted.body === retried.body && accepted.key === retried.key &&
      retried.reply.replayed && retried.reply.originalRequestId === accepted.reply.requestId &&
      retried.reply.resultingVersion === 1 && document.querySelector("[data-case=F4]") === null;
  }), true);
  await keeper.evaluate(first, (oldBoard) => {
    const native = window.fetch.bind(window);
    let once = true;
    window.fetch = async (url, init) => {
      if (once && String(url).endsWith("/board")) {
        once = false;
        return new Response(JSON.stringify(oldBoard), { status: 200 });
      }
      return native(url, init);
    };
  }, oldBoard);
  await keeper.click(first, "Refresh");
  await keeper.text(first, "A newer board is required.");
  assert.equal(await keeper.evaluate(first, () => document.querySelector("[data-case=F4]") === null), true);
  await keeper.click(first, "Refresh");
  await keeper.text(first, "Synced to AWS · v2", ".sync-strip");
  await Promise.all([keeper.close(first), spare.close(second), volunteer.close(requester)]);
  return { historicalVersion: 1, currentVersion: 2, exactKeyAndVersionRecovered: true,
    olderBoardResponseRejected: true, departureAvailable: false };
}

let failures = 0;
try {
  const checks = { expiry, conflict, refusal, degraded: degradedService, "walk-in": walkIn, "lost-acceptance": lostAcceptance,
    "reduction-conflict": reductionConflict };
  for (const [name, verify] of Object.entries(checks)) {
    if (selected.length && !selected.includes(name)) continue;
    try {
      result.checks[name] = { ...await verify(), passed: true };
      console.log(`${name}: PASS`);
    } catch (error) {
      failures += 1;
      result.checks[name] = { passed: false, failure: error.message };
      console.error(`${name}: ${error.message}`);
      break; // Leave the failed trial isolated from the next run's polling load.
    }
  }
} finally {
  result.checkedAtUtc = new Date().toISOString();
  writeFileSync(join(out, "browser-results.json"), JSON.stringify(result, null, 2) + "\n");
  for (const browser of [desk, keeper, volunteer, spare]) browser.browser.kill();
}
process.exitCode = Number(Boolean(failures));
