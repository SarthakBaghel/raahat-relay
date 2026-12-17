/** Run the hosted Phase 7 flows using Chrome DevTools over a terminal pipe. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

const [chrome, fixtureFile, api, out] = process.argv.slice(2);
const fixture = JSON.parse(readFileSync(fixtureFile, "utf8"));
mkdirSync(out, { recursive: true, mode: 0o700 });
const browser = spawn(chrome, [
  "--headless=new", "--no-first-run", "--disable-background-networking",
  "--remote-debugging-pipe", `--user-data-dir=${join(out, "chrome")}`, "about:blank",
], { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] });

let sequence = 0;
let wire = "";
const outstanding = new Map();
browser.stdio[4].setEncoding("utf8");
browser.stdio[4].on("data", (chunk) => {
  wire += chunk;
  const frames = wire.split("\0");
  wire = frames.pop();
  for (const frame of frames) {
    const res = JSON.parse(frame);
    const waiting = outstanding.get(res.id);
    if (!waiting) continue;
    outstanding.delete(res.id);
    clearTimeout(waiting.timer);
    if (res.error) waiting.reject(new Error(`Chrome rejected ${waiting.method}`));
    else waiting.resolve(res.result);
  }
});
function command(method, params = {}, sessionId) {
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    const timer = setTimeout(() => {
      outstanding.delete(id);
      reject(new Error(`Chrome timed out on ${method}`));
    }, 14000);
    outstanding.set(id, { resolve, reject, method, timer });
    browser.stdio[3].write(JSON.stringify({ id, method, params, sessionId }) + "\0");
  });
}
async function evaluate(page, func, ...args) {
  const res = await command("Runtime.evaluate", {
    expression: `(${func})(...${JSON.stringify(args)})`, returnByValue: true, awaitPromise: true,
  }, page.sessionId);
  if (res.exceptionDetails) throw new Error(`Browser evaluation failed: ${res.exceptionDetails.exception?.description?.split("\n")[0] ?? "script error"}`);
  return res.result.value;
}
async function until(page, desc, fn, args = [], ms = 12000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const value = await evaluate(page, fn, ...args);
    if (value) return value;
    await delay(200);
  }
  throw new Error(`Timed out: ${desc}`);
}
async function page(trial, actor, width = 1050) {
  const { targetId } = await command("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await command("Target.attachToTarget", { targetId, flatten: true });
  const result = { sessionId, targetId };
  await command("Target.activateTarget", { targetId });
  await command("Emulation.setDeviceMetricsOverride", { width, height: 850, deviceScaleFactor: 1, mobile: width === 360 }, sessionId);
  const next = await command("Page.navigate", { url: trial ? fixture.trials[trial][actor] : fixture.origin }, sessionId);
  assert.equal(next.errorText, undefined, "Hosted navigation failed");
  if (trial) {
    await until(result, `${trial} board`, () => Boolean(document.querySelector(".sync-strip")?.textContent));
    assert.equal(await evaluate(result, () => location.hash), "");
  }
  return result;
}
const close = (...pages) => Promise.all(pages.map(({ targetId }) => command("Target.closeTarget", { targetId })));
function text(page, phrase, within = "body", ms) {
  return until(page, phrase, (phrase, within) => document.querySelector(within)?.textContent.includes(phrase), [phrase, within], ms);
}
async function click(page, label, within = "body") {
  await command("Target.activateTarget", { targetId: page.targetId });
  await until(page, `button ${label}`, (label, within) => {
    const array = [...(document.querySelector(within)?.querySelectorAll("button") ?? [])];
    const node = array.find((button) => button.textContent.trim().startsWith(label) && !button.disabled);
    if (!node) return false;
    node.click();
    return true;
  }, [label, within]);
}
function buttonState(page, label, within = "body") {
  return evaluate(page, (label, within) => {
    const node = [...(document.querySelector(within)?.querySelectorAll("button") ?? [])]
      .find((button) => button.textContent.trim().startsWith(label));
    return node ? { disabled: node.disabled, height: node.getBoundingClientRect().height } : null;
  }, label, within);
}
async function apiRead(page, path) {
  for (let attempt = 0; attempt < 4; attempt++) {
    await delay(300 + attempt * 420);
    const response = await evaluate(page, async (base, route) => {
      const link = JSON.parse(sessionStorage.getItem("raahat-invitation"));
      try {
        const reply = await fetch(`${base}/v1/runs/${link.run}/${route}`, {
          headers: { Authorization: `Bearer ${link.token}` },
        });
        return { status: reply.status, body: await reply.json() };
      } catch {
        return null;
      }
    }, api, path);
    if (response && response.status !== 429 && response.status < 500) return response;
  }
  throw new Error(`Live API read unavailable for ${path}`);
}
async function capture(page, name) {
  const res = await command("Page.captureScreenshot", { format: "png" }, page.sessionId);
  writeFileSync(join(out, name), Buffer.from(res.data, "base64"), { mode: 0o600 });
}
async function noOverflow(page) {
  assert.equal(await evaluate(page, () => document.documentElement.scrollWidth <= innerWidth), true, "Horizontal overflow at phone width");
}

const results = {};
try {
  const guest = await page();
  await text(guest, "Open your private trial invitation");
  assert.equal(await evaluate(guest, () => Boolean(document.querySelector(".sync-strip"))), false);
  await close(guest);
  const expiry = await page("expiring", "coordinator-a");
  await text(expiry, "4/4 people proposed");
  assert.equal((await buttonState(expiry, "Approve Raahat plan")).disabled, false);
  await command("Page.setWebLifecycleState", { state: "frozen" }, expiry.sessionId);

  for (const [name, expected] of [["nine", [9, 5, 9]], ["fifteen", [15, 12, 12]]]) {
    const coordinator = await page(name, "coordinator-a");
    await text(coordinator, "Delhi shelter directory");
    await text(coordinator, "Current availability unknown.");
    const live = await apiRead(coordinator, "plan");
    assert.equal(live.status, 200);
    const order = [["Raahat", "raahat"], ["Nearest first", "nearestFirst"], ["Best fit", "bestFit"]];
    for (let i = 0; i < order.length; i++) {
      const [label, method] = order[i];
      await click(coordinator, label, ".method-options");
      const compare = live.body.comparisons[method];
      assert.equal(compare.peopleProposed, expected[i]);
      await text(coordinator, `${compare.peopleProposed}/${compare.peopleRequested}`, ".method-summary");
      const observed = await evaluate(coordinator, () => Object.fromEntries(
        [...document.querySelectorAll(".allocation-site")].map((site) => [site.dataset.site, [...site.querySelectorAll("[data-segment]")]
          .map((row) => [row.dataset.segment, Number(row.dataset.places)])])));
      for (const [id, row] of Object.entries(compare.sites)) {
        const pieces = [
          ["committed", row.committedPlaces],
          ...row.proposedGroups.map((group) => [group.groupId, group.size]),
          ["free", row.freeRemainder],
        ].filter(([, size]) => size > 0);
        assert.deepEqual(observed[id], pieces, `${name}/${method}/${id} segments`);
      }
      assert.equal((await buttonState(coordinator, "Approve Raahat plan")).disabled, method !== "raahat");
    }
    if (name === "nine") await text(coordinator, "Same assignments as Raahat.");
    await click(coordinator, "Raahat", ".method-options");
    await click(coordinator, name === "nine" ? "F4" : "H3a", ".queue");
    const after = await apiRead(coordinator, "board");
    const afterPreview = await apiRead(coordinator, "plan");
    assert.equal(after.body.version, 0);
    assert.equal(afterPreview.body.fingerprint, live.body.fingerprint);
    if (name === "fifteen") await capture(coordinator, "coordinator.png");
    results[name] = { people: expected, allSegmentsMatched: true, comparisonsReadOnly: true };
    await close(coordinator);
  }

  const fair = await page("fairness", "coordinator-a");
  await text(fair, "This proposal serves 2 newer groups", "[data-testid=fairness]");
  await click(fair, "Review pending family");
  await text(fair, "Eligible, waiting in this plan", ".queue + .case-row");
  await close(fair);

  const none = await page("directory-only", "coordinator-a");
  await text(none, "No confirmed placement available");
  await text(none, "Unknown", "[data-board-site=directory-example]");
  assert.equal((await buttonState(none, "Approve Raahat plan")).disabled, true);
  await close(none);

  const caretaker = await page("two-families", "caretaker-a", 360);
  await text(caretaker, "F4", "[data-case=F4]");
  await text(caretaker, "F3", "[data-case=F3]");
  await noOverflow(caretaker);
  assert.equal(await evaluate(caretaker, () => document.body.textContent.includes("Delhi shelter directory")), false);
  assert.ok((await buttonState(caretaker, "Accept", "[data-case=F4]")).height >= 44);
  await command("Input.dispatchKeyEvent", { type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 }, caretaker.sessionId);
  await command("Input.dispatchKeyEvent", { type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 }, caretaker.sessionId);
  assert.equal(await evaluate(caretaker, () => document.activeElement?.matches(":focus-visible")), true);
  await evaluate(caretaker, () => { document.documentElement.style.filter = "grayscale(1)"; });
  await capture(caretaker, "caretaker-360-grayscale.png");
  await click(caretaker, "Accept", "[data-case=F4]");
  await text(caretaker, "Accepted", "[data-case=F4]");
  await text(caretaker, "Reserved", "[data-case=F3]");
  await click(caretaker, "Decline", "[data-case=F3]");
  await click(caretaker, "Confirm decline", "[data-case=F3]");
  await until(caretaker, "declined row gone", () => !document.querySelector("[data-case=F3]"));
  await text(caretaker, "Accepted", "[data-case=F4]");
  const caretakerState = await apiRead(caretaker, "board");
  assert.equal(caretakerState.body.shelters.A.usablePlaces, 3);
  await noOverflow(caretaker);
  await close(caretaker);

  const other = await page("last-four", "coordinator-b");
  await click(other, "Refresh");
  await text(other, "4/8 people proposed", ".method-summary");
  await evaluate(other, () => {
    Object.defineProperty(document, "visibilityState", { value: "hidden" });
    const original = window.fetch.bind(window);
    window.phase7Pause = true;
    window.fetch = async (input, init) => {
      if (window.phase7Pause && String(input).endsWith("/board") && (init?.method ?? "GET") === "GET") {
        await new Promise((_, reject) => init.signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError"))));
      }
      const result = await original(input, init);
      if (String(input).endsWith("/plans/approve")) window.phase7ConflictHttp = result.status;
      return result;
    };
  });
  const winner = await page("last-four", "coordinator-a");
  await click(winner, "Refresh");
  await text(winner, "4/8 people proposed", ".method-summary");
  await click(winner, "Approve Raahat plan");
  await text(winner, "Reservation confirmed.");
  await evaluate(other, () => { window.phase7Pause = false; });
  await click(other, "Approve Raahat plan");
  try {
    await text(other, "still waiting.");
    await text(other, "4 committed and 0 available.");
  } catch (error) {
    const diagnostic = await evaluate(other, () => ({
      http: window.phase7ConflictHttp,
      notices: [...document.querySelectorAll(".notice")].map((node) => node.textContent.trim()),
      sync: document.querySelector(".sync-strip")?.textContent,
      approvalDisabled: [...document.querySelectorAll("button")].find((node) => node.textContent === "Approve Raahat plan")?.disabled,
    }));
    throw new Error(`${error.message}: ${JSON.stringify(diagnostic)}`);
  }
  assert.equal(await evaluate(other, () => window.phase7ConflictHttp), 409);
  assert.equal((await buttonState(other, "Approve Raahat plan")).disabled, true);
  await close(winner, other);

  const volunteer = await page("journey", "volunteer-a", 360);
  const shelter = await page("journey", "caretaker-a");
  const desk = await page("journey", "coordinator-a");
  await click(volunteer, "Create request");
  await text(volunteer, "Request confirmed.");
  const created = await apiRead(volunteer, "board");
  const group = Object.keys(created.body.groups)[0];
  assert.ok(group);
  assert.equal(await evaluate(volunteer, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await click(shelter, "Refresh");
  await text(shelter, "v1", ".sync-strip");
  await click(shelter, "Update total");
  await evaluate(shelter, () => {
    const input = document.querySelector('input[type="number"]');
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "4");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(shelter, "Save offer");
  await text(shelter, "Offer update confirmed.");
  await click(desk, "Refresh");
  await click(desk, "Approve Raahat plan");
  await text(desk, "Reservation confirmed.");
  await click(shelter, "Refresh");
  await click(shelter, "Accept", `[data-case="${group}"]`);
  await text(shelter, "Accept confirmed.");
  await click(volunteer, "Refresh");
  await text(volunteer, "The caretaker accepted the group.");
  assert.equal(await evaluate(volunteer, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await evaluate(volunteer, () => {
    const actual = window.fetch.bind(window);
    window.phase7Sent = [];
    window.fetch = async (input, init) => {
      const res = await actual(input, init);
      if (String(input).endsWith("/actions") && JSON.parse(init?.body ?? "{}").action === "depart") {
        window.phase7Sent.push({ key: init.headers["Idempotency-Key"], body: init.body, status: res.status });
        if (window.phase7Sent.length === 1 && res.status === 200) throw new TypeError("Simulated missing response");
      }
      return res;
    };
  });
  await click(volunteer, "Request departure");
  await text(volunteer, "Action outcome unconfirmed.");
  assert.equal(await evaluate(volunteer, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await click(volunteer, "Retry original action");
  await text(volunteer, "Original receipt recovered.");
  await text(volunteer, "Proceed together", "[data-testid=travel]");
  const sameCommand = await evaluate(volunteer, () => window.phase7Sent.length === 2 &&
    window.phase7Sent[0].key === window.phase7Sent[1].key &&
    window.phase7Sent[0].body === window.phase7Sent[1].body && window.phase7Sent.every((row) => row.status === 200));
  assert.equal(sameCommand, true);
  await capture(volunteer, "volunteer-360.png");
  await command("Network.enable", {}, volunteer.sessionId);
  await command("Network.emulateNetworkConditions", {
    offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0,
  }, volunteer.sessionId);
  await text(volunteer, "Offline. Wait for confirmation");
  assert.equal(await evaluate(volunteer, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await command("Network.emulateNetworkConditions", {
    offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1,
  }, volunteer.sessionId);
  await text(volunteer, "Proceed together", "[data-testid=travel]");
  await click(shelter, "Refresh");
  await click(shelter, "Confirm arrival", `[data-case="${group}"]`);
  await text(shelter, "Confirm arrival confirmed.");
  await click(volunteer, "Refresh");
  await text(volunteer, "Arrival confirmed");
  await click(desk, "Refresh");
  await text(desk, "Arrival confirmed", ".event-list");
  const history = await apiRead(desk, "events");
  assert.equal(history.body.events.filter((event) => event.operation === "DEPART_REFERRAL").length, 1);
  assert.equal(history.body.events.filter((event) => event.operation === "CONFIRM_ARRIVAL").length, 1);
  assert.equal((await apiRead(volunteer, "events")).status, 403);
  await noOverflow(volunteer);
  await close(volunteer, shelter, desk);

  const travelling = await page("travelling", "volunteer-a", 360);
  const withdrawing = await page("travelling", "caretaker-a");
  await text(travelling, "Proceed together", "[data-testid=travel]");
  await click(withdrawing, "Withdraw offer");
  await click(withdrawing, "Confirm withdrawal");
  await text(withdrawing, "Withdrawal confirmed.");
  await click(travelling, "Refresh");
  await text(travelling, "Wait for the coordinator");
  assert.equal(await evaluate(travelling, () => Boolean(document.querySelector("[data-testid=travel]"))), false);
  await close(travelling, withdrawing);

  await command("Page.setWebLifecycleState", { state: "active" }, expiry.sessionId);
  await click(expiry, "Refresh");
  await text(expiry, "No confirmed placement available", "body", 125000);
  assert.equal((await buttonState(expiry, "Approve Raahat plan")).disabled, true);
  assert.equal((await apiRead(expiry, "board")).body.version, 0);
  await close(expiry);
  Object.assign(results, {
    fairnessWarning: true, coordinatorOnlyDirectory: true, noPlacementAndExpiredApprovalBlocked: true,
    caretaker360NoOverflow: true, volunteer360NoOverflow: true, greyscaleAndKeyboard: true,
    keyboardFocusVisible: true, independentCaretakerRows: true, liveConflictHttp: 409,
    lostReplySameKeyAndBody: true, offlineDirectionsBlocked: true, reviewDirectionsRemoved: true,
    noDirectionsBeforeDeparture: true, arrivalRecordedOnce: true, volunteerHistoryForbidden: true,
    environment: "Terminal-driven headless Chrome on the Amplify site and deployed AWS API",
    checkedAtUtc: new Date().toISOString(),
  });
  writeFileSync(join(out, "result.json"), JSON.stringify(results, null, 2) + "\n");
  console.log("Phase 7 hosted browser checks passed for all three roles.");
} finally {
  browser.kill();
}
