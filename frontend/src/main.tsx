import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

type Invitation = { run: string; token: string };
type Board = {
  role: string;
  requestId: string;
  serverTime: string;
  groups: Record<string, { size: number; requirement: string; status: string }>;
  shelters: Record<string, { category: string; offerStatus: string }>;
};

const storageKey = "raahat-invitation";
const apiUrl = import.meta.env.VITE_API_URL?.replace(/\/$/, "");

function validInvite(run: string, token: string) {
  return /^[\w-]{1,64}$/.test(run) && /^[\w-]{32,128}$/.test(token);
}

function openInvitation(): Invitation | null {
  const hash = new URLSearchParams(location.hash.slice(1));
  if (hash.has("token") || hash.has("run")) {
    const run = hash.get("run") ?? "";
    const token = hash.get("token") ?? "";
    history.replaceState(null, "", location.pathname + location.search);
    sessionStorage.removeItem(storageKey);
    if (!validInvite(run, token)) return null;
    const value = { run, token };
    sessionStorage.setItem(storageKey, JSON.stringify(value));
    return value;
  }
  const saved = sessionStorage.getItem(storageKey);
  if (!saved) return null;
  try {
    const { run, token } = JSON.parse(saved);
    return validInvite(run, token) ? { run, token } : null;
  } catch {
    return null;
  }
}

function App({ invitation }: { invitation: Invitation | null }) {
  const [board, setBoard] = useState<Board | null>(null);
  const [message, setMessage] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [loading, setLoading] = useState(Boolean(invitation && apiUrl));

  useEffect(() => {
    if (!invitation || !apiUrl) return;
    const controller = new AbortController();
    setLoading(true);
    setMessage("");
    fetch(`${apiUrl}/v1/runs/${encodeURIComponent(invitation.run)}/board`, {
      headers: { Authorization: `Bearer ${invitation.token}` },
      signal: controller.signal,
      cache: "no-store",
    })
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.message ?? "The board is unavailable.");
        if (!controller.signal.aborted) setBoard(data as Board);
      })
      .catch((error: Error) => {
        if (controller.signal.aborted) return;
        setBoard(null);
        setMessage(error instanceof TypeError ? "Could not reach the service. Try refreshing." : error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [invitation, attempt]);

  const roleLabels: Record<string, string> = {
    COORDINATOR: "Coordinator",
    VOLUNTEER: "Volunteer",
    CARETAKER: "Caretaker",
  };
  return (
    <main>
      <p className="simulation">Simulated winter night · No live reservations</p>
      <h1>Raahat Relay</h1>
      <p className="intro">Winter shelter coordination for a staged trial.</p>
      <section aria-labelledby="board-heading" aria-busy={loading}>
        <div className="heading">
          <h2 id="board-heading">{board ? `${roleLabels[board.role] ?? "Trial"} board` : "Trial board"}</h2>
          {invitation && apiUrl && <button disabled={loading} onClick={() => setAttempt(attempt + 1)}>Refresh</button>}
        </div>
        {!invitation && <p>Open your private trial invitation to view your assigned cases.</p>}
        {!apiUrl && invitation && <p>The board is unavailable until the API address is configured.</p>}
        {loading && <p role="status">Loading the board…</p>}
        {message && <p role="alert">{message}</p>}
        {board && (
          <>
            <h3>Family requests</h3>
            {Object.entries(board.groups).length ? (
              <ul>
                {Object.entries(board.groups).map(([id, group]) => (
                  <li key={id}><strong>{id}</strong><span>{group.size} people · {group.requirement === "FAMILY" ? "Together" : "General"}</span><span>{group.status === "OPEN" ? "Waiting" : group.status}</span></li>
                ))}
              </ul>
            ) : <p>No assigned cases.</p>}
            {Object.keys(board.shelters).length > 0 && <>
              <h3>Shelters</h3>
              <ul>{Object.entries(board.shelters).map(([id, site]) => (
                <li key={id}><strong>Staged site {id}</strong><span>{site.offerStatus === "NONE" ? "No offer yet" : site.offerStatus}</span></li>
              ))}</ul>
            </>}
            <p className="trace">Last sync {new Date(board.serverTime).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata" })} IST · Request {board.requestId}</p>
          </>
        )}
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App invitation={openInvitation()} />);
