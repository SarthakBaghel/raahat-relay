/** Read-only volunteer reload and connection recovery in mobile-sized Chrome. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { browserTrial } from "./browser_trial.mjs";

const [chrome, fixtureFile, out] = process.argv.slice(2);
if (!chrome || !fixtureFile || !out) {
  throw new Error("Usage: node scripts/phase1_browser.mjs CHROME PHASE1_INVITES PRIVATE_OUTPUT_DIRECTORY");
}
const fixture = JSON.parse(readFileSync(fixtureFile, "utf8"));
assert.ok(Date.parse(fixture.expiresAt) > Date.now(), "Seed a fresh Phase 1 run before testing.");
const { browser, page, command, until, text, evaluate, noOverflow, buttonState } =
  browserTrial({ chrome, fixture: { origin: "about:blank" }, out });
try {
  const mobile = await page(null, null, 360);
  const send = (method, params) => command(method, params, mobile.sessionId);
  const network = { latency: 180, downloadThroughput: 200000, uploadThroughput: 75000, connectionType: "cellular3g" };
  const connect = (offline) => send("Network.emulateNetworkConditions", { ...network, offline });
  await send("Emulation.setTouchEmulationEnabled", { enabled: true });
  await send("Network.setCacheDisabled", { cacheDisabled: true });
  await connect(false);
  await send("Page.navigate", { url: fixture.links["volunteer-a"] });

  async function checkBoard(previous = "") {
    const trace = await until(mobile, "new authorized board read", (prior) => {
      const id = document.querySelector(".trace")?.textContent;
      return id && id !== prior && document.querySelector(".sync-strip")?.textContent.includes("Synced to AWS · v0") && id;
    }, [previous], 20000);
    await text(mobile, "Case F4", ".volunteer-case h2");
    await text(mobile, "4 people", ".group-count");
    await text(mobile, "Wait for confirmation", ".instruction");
    await noOverflow(mobile);
    assert.ok(await evaluate(mobile, () => !location.hash && !document.querySelector("[data-testid=travel]")));
    await until(mobile, "request controls available", () => !!document.querySelector(".form button:enabled"));
    return trace;
  }

  const initial = await checkBoard();
  await send("Page.reload", { ignoreCache: true });
  await until(mobile, "uncached reload", () => performance.getEntriesByType("navigation")[0]?.type === "reload");
  const refreshed = await checkBoard(initial);
  await connect(true);
  await text(mobile, "Offline. Wait for confirmation");
  await text(mobile, "Last known board · v0", ".sync-strip");
  assert.ok((await buttonState(mobile, "Create request")).disabled);
  assert.ok((await buttonState(mobile, "Cancel request")).disabled);
  await connect(false);
  const reconnected = await checkBoard(refreshed);
  assert.equal(new Set([initial, refreshed, reconnected]).size, 3);
  console.log(JSON.stringify({
    environment: "Headless Chrome with touch and network emulation", width: 360, network,
    physicalPhoneVerified: false, checkedAtUtc: new Date().toISOString(),
    caseId: "F4", people: 4, boardVersion: 0, distinctBoardReads: 3,
    fragmentCleared: true, reloadWithoutSignIn: true, offlineWritesDisabled: true,
    reconnected: true, noHorizontalOverflow: true,
  }, null, 2));
} finally {
  browser.kill();
}
