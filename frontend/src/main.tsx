import { createRoot } from "react-dom/client";
import { CoordinatorView } from "./coordinator";
import { CaretakerView, VolunteerView } from "./roleViews";
import { apiUrl, ist, openInvitation, roleLabel } from "./trial";
import type { Invitation } from "./trial";
import { useTrial } from "./useTrial";
import "./style.css";

function App({ invitation }: { invitation: Invitation | null }) {
  const state = useTrial(invitation);
  const { board, plan, history, now, blocked, stale, readError, notice, loading, connected, pending, sending,
    refresh, retry, write, offerReview, discardOfferReview } = state;
  return (
    <main>
      <header className="masthead">
        <div>
          <p className="simulation">Simulated winter night · No live reservations</p>
          <h1>Raahat Relay</h1>
        </div>
        <div className="masthead-status">
          {board && <span className="role-tag">{roleLabel[board.role]} board</span>}
          {invitation && apiUrl && <button className="secondary" type="button" disabled={!connected || sending}
            onClick={() => void refresh(true)}>Refresh</button>}
        </div>
      </header>
      {!invitation && <section className="panel invitation"><h2>Private trial</h2><p>Open your private trial invitation to view your assigned cases.</p></section>}
      {invitation && !apiUrl && <p role="alert">The API address is unavailable.</p>}
      {loading && !board && <p role="status">Loading the board…</p>}
      {invitation && !connected && <p className="notice error" role="alert">Offline. Wait for confirmation before continuing.</p>}
      {readError && <p className="notice error" role="alert">{readError}</p>}
      {board && stale && !readError && connected && <p className="notice error" role="alert">Connection stale. Refresh before continuing.</p>}
      {notice && <p className={`notice ${notice.tone}`} role={notice.tone === "error" ? "alert" : "status"}>{notice.text}</p>}
      {pending && <div className="notice warning" role="status">
        <strong>{sending ? "Sending action. Wait for confirmation." : "Action outcome unconfirmed. Wait for confirmation."}</strong>
        {!sending && <button type="button" className="secondary" disabled={!connected} onClick={() => void retry()}>
          Retry original action
        </button>}
      </div>}
      {board && <>
        <div className="sync-strip"><span>{stale ? "Last known board" : "Synced to AWS"} · v{board.version}</span>
          <span>Last sync {ist(board.serverTime)}</span></div>
        {board.role === "COORDINATOR" && <CoordinatorView {...{ board, plan, history, now, blocked, write }} />}
        {board.role === "VOLUNTEER" && <VolunteerView {...{ board, now, blocked, write }} unsafeToTravel={blocked} />}
        {board.role === "CARETAKER" && <CaretakerView {...{ board, now, blocked, write, offerReview, discardOfferReview }} />}
        <footer className="trace">AWS request · {board.requestId}</footer>
      </>}
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<App invitation={openInvitation()} />);
