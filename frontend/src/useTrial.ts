import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, caseName, siteName, apiUrl, readApi } from "./trial";
import type { Board, History, Invitation, OfferReview, Plan, Receipt, RunWrite, Write } from "./trial";

const commandStorage = "raahat-command";
const reviewStorage = "raahat-offer-review";
const POLL_MS = 5000;

function sessionValue<T>(slot: string, invite: Invitation | null): T | null {
  if (!invite) return null;
  try {
    const item = JSON.parse(sessionStorage.getItem(slot) ?? "null");
    return item?.run === invite.run ? item.value ?? item.command ?? null : null;
  } catch { return null; }
}

function conflictSummary(before: Board | null, after: Board | null) {
  if (!before || !after) return "";
  const changedSites = Object.entries(after.shelters).filter(([id, site]) => {
    const old = before.shelters[id];
    return old && (old.committedPlaces !== site.committedPlaces || old.offerStatus !== site.offerStatus ||
      old.usablePlaces !== site.usablePlaces);
  });
  const summaries = changedSites.map(([id, site]) => site.offerStatus === "WITHDRAWN" ? `${siteName(id)} withdrew its offer.` :
    `${siteName(id)} now has ${site.committedPlaces ?? 0} committed and ${site.usablePlaces ?? 0} available.`);
  const held = Object.entries(after.groups).filter(([id, group]) => before.groups[id]?.status === "OPEN" && group.status === "HELD");
  const waiting = Object.entries(after.groups).filter(([, group]) => group.status === "OPEN");
  if (held.length) summaries.push(`${held.map(([id]) => caseName(id)).join(", ")} now reserved.`);
  if (waiting.length && after.role === "COORDINATOR") summaries.push(`${waiting.map(([id]) => caseName(id)).join(", ")} still waiting.`);
  return summaries.join(" ");
}

export function useTrial(invite: Invitation | null) {
  const [board, setBoard] = useState<Board | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [history, setHistory] = useState<History | null>(null);
  const [readError, setReadError] = useState("");
  const [connected, setConnected] = useState(navigator.onLine);
  const [loading, setLoading] = useState(Boolean(invite && apiUrl));
  const [notice, setNotice] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [pending, setPending] = useState<Write | null>(() => sessionValue(commandStorage, invite));
  const [offerReview, setOfferReview] = useState<OfferReview | null>(() => sessionValue(reviewStorage, invite));
  const [sending, setSending] = useState(false);
  const [tick, setTick] = useState(performance.now());
  const boardRef = useRef<Board | null>(null);
  const historyRef = useRef<History | null>(null);
  const readRef = useRef<AbortController | null>(null);
  const sentRef = useRef(false);
  const commandRef = useRef(pending);
  const automaticVersion = useRef<number | null>(null);
  const serverClock = useRef<{ server: number; synced: number } | null>(null);

  const refresh = useCallback(async (force = false): Promise<Board | null> => {
    if (!invite || !apiUrl || (!force && (sentRef.current || readRef.current))) return null;
    readRef.current?.abort();
    const controller = new AbortController();
    readRef.current = controller;
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(6000)]);
    const started = performance.now();
    if (!boardRef.current || force) setLoading(true);
    try {
      const next = await readApi<Board>(invite, "board", undefined, signal);
      if (readRef.current !== controller || controller.signal.aborted) return null;
      if (boardRef.current && next.version < boardRef.current.version) {
        setReadError("A newer board is required. Refresh before continuing.");
        return null;
      }
      const received = performance.now();
      if (boardRef.current?.version !== next.version) setPlan(null);
      serverClock.current = { server: Date.parse(next.serverTime) + (received - started), synced: received };
      boardRef.current = next;
      setBoard(next);
      setTick(received);
      setReadError("");
      if (next.role === "COORDINATOR") {
        const [currentPlan, recent] = await Promise.allSettled([
          readApi<Plan>(invite, "plan", undefined, signal),
          historyRef.current?.throughVersion === next.version ? Promise.resolve(historyRef.current) :
            readApi<History>(invite, `events?limit=12&afterVersion=${Math.max(0, next.version - 12)}&throughVersion=${next.version}`, undefined, signal),
        ]);
        if (readRef.current !== controller || controller.signal.aborted) return null;
        setPlan(currentPlan.status === "fulfilled" && currentPlan.value.version === next.version ? currentPlan.value : null);
        if (recent.status === "fulfilled") {
          historyRef.current = recent.value;
          setHistory(recent.value);
        }
      }
      return next;
    } catch (error) {
      if (readRef.current !== controller || controller.signal.aborted) return null;
      if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
        boardRef.current = null;
        setBoard(null);
      }
      setPlan(null);
      setReadError(error instanceof ApiError ? error.message : "Connection stale. Refresh before continuing.");
      return null;
    } finally {
      if (readRef.current === controller) {
        readRef.current = null;
        setLoading(false);
      }
    }
  }, [invite]);

  useEffect(() => {
    void refresh();
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, POLL_MS);
    const timer = window.setInterval(() => setTick(performance.now()), 500);
    function reconnect() {
      setConnected(navigator.onLine);
      if (navigator.onLine && !sentRef.current) void refresh(true);
    }
    function visibility() {
      if (document.visibilityState === "visible" && !sentRef.current) void refresh(true);
    }
    window.addEventListener("offline", reconnect);
    window.addEventListener("online", reconnect);
    document.addEventListener("visibilitychange", visibility);
    return () => {
      clearInterval(interval);
      clearInterval(timer);
      readRef.current?.abort();
      window.removeEventListener("offline", reconnect);
      window.removeEventListener("online", reconnect);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [refresh]);

  const synced = serverClock.current;
  const now = synced ? synced.server + Math.max(0, tick - synced.synced) : Date.now();
  const stale = !connected || Boolean(readError) || !synced || tick - synced.synced > 11000;
  const blocked = stale || Boolean(pending) || sending || loading;

  const saveReview = (next: OfferReview | null) => {
    setOfferReview(next);
    if (next && invite) sessionStorage.setItem(reviewStorage, JSON.stringify({ run: invite.run, value: next }));
    else sessionStorage.removeItem(reviewStorage);
  };

  const send = async (write: Write) => {
    if (!invite || sentRef.current || !navigator.onLine) return;
    const previous = boardRef.current;
    sentRef.current = true;
    readRef.current?.abort();
    readRef.current = null;
    commandRef.current = write;
    setPending(write);
    setSending(true);
    setPlan(null);
    setNotice(null);
    sessionStorage.setItem(commandStorage, JSON.stringify({ run: invite.run, command: write }));
    let receipt: Receipt | undefined;
    let rejected: ApiError | undefined;
    try {
      receipt = await readApi<Receipt>(invite, write.path, write, AbortSignal.timeout(8500));
    } catch (error) {
      if (error instanceof ApiError && error.status < 500 && error.status !== 429 && error.status !== 408) rejected = error;
      else setNotice({ tone: "error", text: "Reply unavailable. Wait for confirmation and retry the same action." });
    }
    if (receipt || rejected) {
      const updated = await refresh(true);
      if (rejected) {
        const offer = write.method === "PUT" && write.path.startsWith("shelters/") && write.path.endsWith("/offer");
        if (rejected.status === 409 && offer) saveReview({ path: write.path, body: write.body });
        const summary = rejected.status === 409 ? conflictSummary(previous, updated) : "";
        const followup = rejected.status === 409 ? " Review the refreshed case before confirming again." : "";
        setNotice({ tone: "error", text: [rejected.message, summary, followup.trim()].filter(Boolean).join(" ") });
      } else if (receipt) {
        if (write.path === offerReview?.path && write.body.action === offerReview.body.action &&
            write.body.offeredTotal === offerReview.body.offeredTotal) saveReview(null);
        setNotice({ tone: "info", text: receipt.replayed ? "Original receipt recovered. The current board controls your next action." :
          `${write.label} confirmed.` });
        if (!updated || updated.version < receipt.resultingVersion) setReadError("Refresh to confirm the current state.");
      }
      commandRef.current = null;
      sessionStorage.removeItem(commandStorage);
      setPending(null);
    }
    sentRef.current = false;
    setSending(false);
  };

  const write: RunWrite = async (path, method, body, label) => {
    if (blocked || commandRef.current) return;
    await send({ path, method, body, label, key: crypto.randomUUID() });
  };
  const retry = async () => {
    if (commandRef.current) await send(commandRef.current);
  };

  useEffect(() => {
    if (board?.role !== "COORDINATOR" || !board.expiryCleanupPending || blocked ||
        document.visibilityState !== "visible" || readRef.current || automaticVersion.current === board.version) return;
    automaticVersion.current = board.version;
    void write("reconcile", "POST", { expectedVersion: board.version }, "Expiry reconciliation");
  }, [board, blocked, now, write]);

  return { board, plan, history, now, stale, blocked, loading, readError, notice, pending, sending, connected,
    refresh, write, retry, offerReview, discardOfferReview: () => saveReview(null) };
}
