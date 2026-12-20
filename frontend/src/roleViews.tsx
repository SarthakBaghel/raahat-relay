import { useState } from "react";
import type { FormEvent } from "react";
import {
  actionAvailable, actionLabel, caseName, ist, landmarkLabel, past, remaining, siteName, statusLabel, titleFor,
} from "./trial";
import type { Action, Board, Group, OfferReview, RunWrite, Site, Status } from "./trial";

export type ViewProps = { board: Board; now: number; blocked: boolean; replay?: boolean; write: RunWrite };

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="empty">{children}</p>;
}

export function StatusBadge({ status }: { status: Status }) {
  const tone = status === "REVIEW" ? "danger" : status === "ARRIVED" || status === "ACCEPTED" ? "good" :
    status === "OPEN" || status === "HELD" ? "warning" : "neutral";
  return <span className={`badge ${tone}`}>{statusLabel[status]}</span>;
}

export function RequestForm({ board, blocked, write }: Omit<ViewProps, "now">) {
  const landmarks = board.requestLandmarks ?? [];
  const [choice, setChoice] = useState("");
  const [size, setSize] = useState(4);
  const [requirement, setRequirement] = useState("FAMILY");
  const selected = landmarks.includes(choice) ? choice : landmarks[0] ?? "";
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!selected) return;
    void write("groups", "POST", { expectedVersion: board.version, landmarkId: selected, size, requirement }, "Request");
  }

  return (
    <section className="panel">
      <h2>Report a group</h2>
      <form className="form" onSubmit={submit}>
        <label>Trial landmark<select value={selected} onChange={(event) => setChoice(event.target.value)} required>
          {!landmarks.length && <option value="">No landmark configured</option>}
          {landmarks.map((id) => <option key={id} value={id}>{landmarkLabel(id)}</option>)}
        </select></label>
        <label>People<input type="number" min={1} max={10} required value={size}
          onChange={(event) => setSize(Number(event.target.value))} /></label>
        <label>Accommodation<select value={requirement} onChange={(event) => setRequirement(event.target.value)}>
          <option value="FAMILY">Family accommodation</option><option value="GENERAL">General accommodation</option>
        </select></label>
        <button disabled={blocked || !selected || !Number.isInteger(size) || size < 1 || size > 10}>Create request</button>
      </form>
    </section>
  );
}

const bilingual: Partial<Record<Action, string>> = { accept: "स्वीकार करें", arrive: "आगमन की पुष्टि करें" };

export function Actions({ board, now, blocked, write, id, include = [] }: ViewProps & { id: string; include?: Action[] }) {
  const [confirmation, setConfirmation] = useState<{ action: Action; version: number; referral?: string } | null>(null);
  const [reason, setReason] = useState("UNABLE_TO_ADMIT");
  const group = board.groups[id];
  const actions = (board.permittedActions[id] ?? []).filter((action) => !include.length || include.includes(action));
  const ref = group.referral?.referralId;
  function submit(action: Action) {
    setConfirmation(null);
    void write(`groups/${encodeURIComponent(id)}/actions`, "POST", {
      expectedVersion: board.version, action, ...(ref ? { referralId: ref } : {}),
      ...(action === "refuse_arrival" ? { reason } : {}),
    }, actionLabel[action]);
  }
  return <>
    {actions.length > 0 && <div className="button-row">
      {actions.map((action) => (
        <button key={action} type="button" className={["decline", "cancel", "refuse_arrival"].includes(action) ? "secondary" : ""}
          disabled={blocked || !actionAvailable(board, id, action, now)}
          onClick={() => {
            if (["decline", "cancel", "refuse_arrival"].includes(action)) {
              setConfirmation({ action, version: board.version, referral: ref });
            } else submit(action);
          }}>
          {actionLabel[action]}{bilingual[action] && <span className="button-translation" lang="hi">{bilingual[action]}</span>}
        </button>
      ))}
    </div>}
    {confirmation && <div className="confirmation" role="group" aria-label={`Confirm ${actionLabel[confirmation.action]} for ${caseName(id)}`}>
      {confirmation.version !== board.version || confirmation.referral !== ref ? <p>The case changed. Review its current actions.</p> : <>
        <p>{actionLabel[confirmation.action]} for case <strong>{caseName(id)}</strong>?</p>
        {confirmation.action === "refuse_arrival" && <label>Reason<select value={reason} onChange={(event) => setReason(event.target.value)}>
          <option value="UNABLE_TO_ADMIT">Unable to admit</option><option value="AT_CAPACITY">At capacity</option>
          <option value="SITE_UNSAFE">Site unsafe</option><option value="OTHER">Other operational reason</option>
        </select></label>}
        <button type="button" disabled={blocked || !actionAvailable(board, id, confirmation.action, now)}
          onClick={() => submit(confirmation.action)}>Confirm {actionLabel[confirmation.action].toLowerCase()}</button>
      </>}
      <button type="button" className="secondary" onClick={() => setConfirmation(null)}>Back</button>
    </div>}
  </>;
}

const instructions: Record<Status, [string, string]> = {
  OPEN: ["Wait for confirmation", "The coordinator is checking for a shelter that can accept the group together."],
  HELD: ["Wait for confirmation", "Places are reserved. The assigned caretaker still needs to accept the group."],
  ACCEPTED: ["Request departure", "The caretaker accepted the group. Wait for Relay to confirm your departure request."],
  IN_TRANSIT: ["Departure confirmed", "The assigned caretaker will confirm your arrival."],
  REVIEW: ["Wait for the coordinator", "The shelter situation changed. Contact the coordinator for an update before proceeding."],
  ARRIVED: ["Arrival confirmed", "The caretaker recorded the group’s arrival."],
  CANCELLED: ["Request cancelled", "The coordinator can see this case is closed."],
};

export function VolunteerView(props: ViewProps & { unsafeToTravel: boolean }) {
  const { board, now, blocked, unsafeToTravel } = props;
  const entries = Object.entries(board.groups).sort(([, a], [, b]) => (b.createdAt ?? "").localeCompare(a.createdAt ?? ""));
  const [selected, choose] = useState("");
  const id = board.groups[selected] ? selected : entries[0]?.[0];
  const group = id ? board.groups[id] : undefined;
  const hasTravelConfirmation = group?.status === "IN_TRANSIT" && Boolean(group.referral) && !unsafeToTravel;
  const waiting = unsafeToTravel || (group?.status === "ACCEPTED" && id && !actionAvailable(board, id, "depart", now));
  const status = group ? (waiting && ["ACCEPTED", "IN_TRANSIT"].includes(group.status) ? "OPEN" : group.status) : "OPEN";
  const [instruction, next] = instructions[status];
  return <div className="role-grid volunteer-grid">
    {group && id ? <section className="panel volunteer-case">
      <div className="spread"><h2>Case {caseName(id)}</h2><StatusBadge status={group.status} /></div>
      {entries.length > 1 && <label>Choose case<select value={id} onChange={(event) => choose(event.target.value)}>
        {entries.map(([key]) => <option key={key} value={key}>{caseName(key)}</option>)}
      </select></label>}
      <p className="group-count"><strong>{group.size}</strong> <span>{group.size === 1 ? "person" : "people"} · {group.requirement === "FAMILY" ? "Stay together" : "General accommodation"}</span></p>
      <div className="instruction" role="status">
        <h3>{instruction}</h3>
        {status === "OPEN" && <span lang="hi">प्रतीक्षा करें</span>}
        <p>{waiting ? "Stay where you are until Relay confirms the current state." : next}</p>
        {group.expiryCleanupPending && <p>The previous hold expired. A fresh confirmation is needed.</p>}
        {group.reviewReason && <p>{titleFor(group.reviewReason)}</p>}
        {group.status === "ACCEPTED" && !waiting && group.referral && <p>Accepted at <strong>{siteName(group.referral.shelterId)}</strong>
          {group.referral.holdUntil ? ` · Held until ${ist(group.referral.holdUntil)}` : ""}</p>}
        {hasTravelConfirmation && group.referral && <div className="travel" data-testid="travel">
          <strong>Proceed together to {siteName(group.referral.shelterId)}</strong>
          {group.travelLandmark && <p>Staged landmark · {landmarkLabel(group.travelLandmark)}</p>}
        </div>}
      </div>
      <Actions {...props} id={id} blocked={blocked} include={["depart", "cancel"]} />
    </section> : <section className="panel"><h2>Your referrals</h2><Empty>No requests yet.</Empty></section>}
    {!props.replay && <RequestForm {...props} />}
  </div>;
}

export function Freshness({ site, now }: { site: Site; now: number }) {
  const fresh = site.offerStatus === "ACTIVE" && site.validUntil && past(site.validUntil, now) ? "STALE" :
    site.freshness ?? "UNKNOWN";
  const current = fresh === "CONFIRMED" || fresh === "EXPIRING";
  const label = { CONFIRMED: "Confirmed", EXPIRING: "Expiring", STALE: "Expired", UNKNOWN: "Unknown", WITHDRAWN: "Withdrawn" }[
    current && site.validUntil && Date.parse(site.validUntil) - now <= 120000 ? "EXPIRING" : fresh];
  return <span className={`badge ${current ? (label === "Expiring" ? "warning" : "good") : "neutral"}`}>
    {label}{current && site.validUntil && ` · ${remaining(site.validUntil, now)} left`}
  </span>;
}

type OfferRecoveryProps = { offerReview: OfferReview | null; discardOfferReview: () => void };

function CapacityForm({ board, blocked, write, siteId, site, offerReview, discardOfferReview }:
    Omit<ViewProps, "now"> & OfferRecoveryProps & { siteId: string; site: Site }) {
  const [draft, setDraft] = useState("");
  const [mode, setMode] = useState<"edit" | "withdraw" | null>(null);
  const [reason, setReason] = useState("SITE_CLOSED");
  const [review, setReview] = useState<{ version: number; offerId: string | null | undefined; total?: number } | null>(null);
  const changed = review && (review.version !== board.version || review.offerId !== site.offerId);
  const path = `shelters/${encodeURIComponent(siteId)}/offer`;
  const unresolved = offerReview?.path === path ? offerReview.body : null;
  const withdrawalUnresolved = unresolved?.action === "withdraw";
  const offerChanged = unresolved && (unresolved.offerId ?? null) !== (site.offerId ?? null);
  function begin(value: typeof mode) {
    setMode(value);
    setReview(null);
    setDraft(String(site.offeredTotal ?? ""));
  }
  function save(event: FormEvent) {
    event.preventDefault();
    const total = Number(draft);
    if (draft === "" || !Number.isInteger(total) || total < 0) return;
    if (total < (site.committedPlaces ?? 0)) setReview({ version: board.version, offerId: site.offerId, total });
    else saveTotal(total);
  }
  function saveTotal(total: number) {
    setMode(null);
    setReview(null);
    void write(path, "PUT", {
      expectedVersion: board.version, category: site.category, offeredTotal: total,
      ...(site.offerId ? { offerId: site.offerId } : {}),
    }, "Offer update");
  }
  function inspectUnresolved() {
    if (!unresolved) return;
    if (withdrawalUnresolved) {
      begin("withdraw");
      setReason(String(unresolved.reason));
      setReview({ version: board.version, offerId: site.offerId });
    } else {
      begin("edit");
      setDraft(String(unresolved.offeredTotal));
    }
  }

  return <section className="panel">
    <h2>Manage the site offer</h2>
    {unresolved && <div className="notice warning" role="status" data-testid="unresolved-offer">
      <strong>{withdrawalUnresolved ? "Withdrawal unresolved" : "Offer change unresolved"}</strong>
      <p>{offerChanged ? "The targeted offer was replaced. Review the latest total and commitments before confirming." :
        "Review the current total and commitments before confirming again."}</p>
      <p>{site.offeredTotal ?? "Unknown"} offered · {site.committedPlaces ?? 0} committed · {site.usablePlaces ?? 0} usable</p>
      <div className="button-row">
        <button className="secondary" disabled={blocked || (withdrawalUnresolved && site.offerStatus !== "ACTIVE")}
          onClick={inspectUnresolved}>{withdrawalUnresolved ? "Review latest offer for withdrawal" : "Review latest offer total"}</button>
        <button className="secondary" onClick={() => { begin(null); discardOfferReview(); }}>Discard unresolved change</button>
      </div>
    </div>}
    {!mode && <div className="button-row">
      <button onClick={() => begin("edit")} disabled={blocked}>Update total</button>
      <button className="secondary" disabled={blocked || site.offerStatus !== "ACTIVE" || !site.offerId}
        onClick={() => { begin("withdraw"); setReview({ version: board.version, offerId: site.offerId }); }}>Withdraw offer</button>
    </div>}
    {mode === "edit" && !review && <form className="form" onSubmit={save}>
      <label>Total places for this run, including current commitments
        <input type="number" min={0} step={1} required value={draft} onChange={(e) => setDraft(e.target.value)} />
      </label>
      <div className="button-row"><button disabled={blocked}>Save offer</button>
        <button className="secondary" type="button" onClick={() => begin(null)}>Back</button></div>
    </form>}
    {review && <div className="confirmation" role="group" aria-label={mode === "withdraw" ? "Confirm site withdrawal" : "Confirm capacity reduction"}>
      {changed ? <p>The board changed. Review the latest offer before confirming.</p> : mode === "withdraw" ? <>
        <p>Withdraw this offer for every referral at {siteName(siteId)}? Travelling groups stay committed and go to manual review.</p>
        <label>Reason<select value={reason} onChange={(e) => setReason(e.target.value)}>
          <option value="SITE_CLOSED">Site closed</option><option value="SITE_UNSAFE">Site unsafe</option>
          <option value="UNABLE_TO_ADMIT">Unable to admit groups</option><option value="OTHER">Other operational reason</option>
        </select></label>
        <button disabled={blocked} onClick={() => {
          if (!site.offerId) return;
          begin(null);
          void write(path, "PUT", { expectedVersion: board.version, offerId: site.offerId, action: "withdraw", reason }, "Withdrawal");
        }}>Confirm withdrawal</button>
      </> : <>
        <p>Reduce to {review.total} places? Unstarted holds may be released. Travelling groups stay committed.</p>
        <button disabled={blocked} onClick={() => { if (review.total !== undefined) saveTotal(review.total); }}>Confirm reduction</button>
      </>}
      <button className="secondary" type="button" onClick={() => begin(null)}>Back</button>
    </div>}
  </section>;
}

export function CaretakerView(props: ViewProps & OfferRecoveryProps) {
  const { board, now } = props;
  const siteEntry = Object.entries(board.shelters)[0];
  const active = Object.entries(board.groups).filter(([, group]) => group.status !== "ARRIVED");
  const arrivals = Object.entries(board.groups).filter(([, group]) => group.status === "ARRIVED");
  if (!siteEntry) return <section className="panel"><h2>Assigned shelter</h2><Empty>This invitation has no site in the current run.</Empty></section>;
  const [siteId, site] = siteEntry;
  return <div className="role-grid caretaker-grid">
    <div className="stack">
      <section className="panel">
        <div className="spread"><h2>{siteName(siteId)}</h2><Freshness site={site} now={now} /></div>
        <dl className="metrics site-metrics">
          <div><dt>Total offered</dt><dd>{site.offeredTotal ?? "—"}</dd></div>
          <div><dt>Committed</dt><dd>{site.committedPlaces ?? 0}</dd></div>
          <div><dt>Usable</dt><dd>{site.validUntil && past(site.validUntil, now) ? 0 : site.usablePlaces ?? 0}</dd></div>
        </dl>
        {site.validUntil && <p className="meta">Offer expiry · {ist(site.validUntil)}</p>}
        {site.reviewReason && <p className="notice error">{titleFor(site.reviewReason)}{site.shortfallPlaces ? ` · Shortfall of ${site.shortfallPlaces}` : ""}</p>}
      </section>
      {!props.replay && <CapacityForm {...props} siteId={siteId} site={site} />}
    </div>
    <section className="panel">
      <h2>Family referrals</h2>
      {active.length ? <ul className="case-list">
        {active.map(([id, group]) => <li className="case-row" key={id} data-case={id}>
          <CaseHeader id={id} group={group} />
          {group.referral?.holdUntil && ["HELD", "ACCEPTED"].includes(group.status) &&
            <p className="meta">Hold expiry · {ist(group.referral.holdUntil)}</p>}
          {group.reviewReason && <p>{titleFor(group.reviewReason)}</p>}
          <Actions {...props} id={id} />
        </li>)}
      </ul> : <Empty>No active referrals at this site.</Empty>}
      {arrivals.length > 0 && <details><summary>Confirmed arrivals · {arrivals.length}</summary>
        <ul className="case-list">{arrivals.map(([id, group]) => <li key={id} className="case-row"><CaseHeader id={id} group={group} /></li>)}</ul>
      </details>}
    </section>
  </div>;
}

export function CaseHeader({ id, group }: { id: string; group: Group }) {
  return <div className="spread"><h3>{caseName(id)} <span>· {group.size} {group.size === 1 ? "person" : "people"}</span></h3>
    <StatusBadge status={group.status} /></div>;
}
