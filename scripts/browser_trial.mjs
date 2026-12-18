/** Drive private hosted trials using Chrome DevTools over a terminal pipe. */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

export function browserTrial({ chrome, fixture, api, out }) {
  mkdirSync(out, { recursive: true, mode: 0o700 });
  const browser = spawn(chrome, [
    "--headless=new", "--no-first-run", "--disable-background-networking",
    "--remote-debugging-pipe", `--user-data-dir=${join(out, "chrome")}`, "about:blank",
  ], { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] });

  let sequence = 0;
  let wire = "";
  const outstanding = new Map();
  const sessions = new Map();
  browser.stdio[4].setEncoding("utf8");
  browser.stdio[4].on("data", (chunk) => {
    wire += chunk;
    const frames = wire.split("\0");
    wire = frames.pop();
    for (const frame of frames) {
      const res = JSON.parse(frame);
      if (res.method === "Network.responseReceived") {
        const target = sessions.get(res.sessionId);
        const response = res.params.response;
        if (target && response.status === 200 && response.url.endsWith("/board")) target.reads.push(Date.now());
      }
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
    const result = { sessionId, targetId, reads: [] };
    sessions.set(sessionId, result);
    await command("Network.enable", {}, sessionId);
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
  const close = (...pages) => Promise.all(pages.map(({ targetId, sessionId }) => {
    sessions.delete(sessionId);
    return command("Target.closeTarget", { targetId });
  }));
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

  return { browser, command, evaluate, until, page, close, text, click, buttonState, apiRead, capture, noOverflow };
}
