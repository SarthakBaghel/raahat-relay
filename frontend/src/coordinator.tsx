import { useState } from "react";
import type { Allocation, Board, History, Method, Plan } from "./trial";
import { caseName, ist, past, siteName, statusLabel, titleFor, waitLabel } from "./trial";
import { Actions, CaseHeader, Empty, Freshness, RequestForm } from "./roleViews";
import type { ViewProps } from "./roleViews";

const methods: { id: Method; name: string }[] = [
  { id: "raahat", name: "Raahat" }, { id: "nearestFirst", name: "Nearest first" }, { id: "bestFit", name: "Best fit" },
];
const numberOrUnknown = (value: number | string | null | undefined) => value ?? "Unknown";

function Segments({ board, plan, result, now }: { board: Board; plan: Plan; result: Allocation; now: number }) {
  return <div className="allocation-sites">
    {Object.entries(result.sites).map(([id, site]) => {
      const pieces = [
        { key: "committed", label: "Already committed", size: site.committedPlaces, style: "committed" },
        ...site.proposedGroups.map((group, i) => ({
          key: group.groupId, label: `Case ${caseName(group.groupId)}`, size: group.size, style: `proposal p${i % 4}`,
        })),
        { key: "free", label: "Unfilled", size: site.freeRemainder, style: "free" },
      ].filter((segment) => segment.size > 0);
      const live = site.offerState === "CURRENT" && board.shelters[id]?.validUntil &&
        !past(board.shelters[id].validUntil, now);
      const offerState = site.offerState === "CURRENT" && !live ? "OFFER_EXPIRED" : site.offerState;
      const eligible = Object.entries(plan.eligibility).filter(([, sites]) => sites[id]?.eligible)
        .map(([group]) => `${caseName(group)} (${board.groups[group].size})`);
      return <div key={id} className="allocation-site" data-site={id}>
        <div className="spread"><h4>{siteName(id)}</h4><span>{live ? `${site.offeredTotal} offered` : titleFor(offerState)}</span></div>
        {live && pieces.length > 0 && <div className="capacity-track" aria-hidden="true">
          {pieces.map((segment) => <span key={segment.key} className={segment.style} style={{ flexGrow: segment.size }} />)}
        </div>}
        {live ? <ul className="segment-key" aria-label={`${siteName(id)} allocation`}>
          {pieces.length ? pieces.map((segment) => <li key={segment.key} data-segment={segment.key} data-places={segment.size}>
            <span className={`swatch ${segment.style}`} aria-hidden="true" /> {segment.label} · {segment.size}
          </li>) : <li>0 offered</li>}
        </ul> : <p className="meta">{site.committedPlaces} committed
          {site.shortfallPlaces ? ` · Shortfall of ${site.shortfallPlaces}` : ""} · 0 available for new proposals</p>}
        {live && eligible.length > 0 && <p className="meta">Eligible before allocation · {eligible.join(", ")}</p>}
      </div>;
    })}
  </div>;
}

function retrievedAt(value?: string | null) {
  if (!value || !Number.isFinite(Date.parse(value))) return "Unknown";
  return new Date(value).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium",
  }) + " IST";
}

function DirectoryPanel({ board }: { board: Board }) {
  const directory = board.directory;
  const [selected, setSelected] = useState("113");
  const entry = directory?.shelters.find((item) => item.directoryCode === selected) ?? directory?.shelters[0];
  return <section className="panel">
    <div className="spread"><h2>Delhi shelter directory</h2>
      {directory && <span className="badge neutral">{directory.synthetic ? "Synthetic example" : "Public record"}</span>}
    </div>
    {!entry || !directory ? <Empty>The reviewed snapshot is temporarily unavailable.</Empty> : <>
      <label>Shelter record<select value={entry.directoryCode} onChange={(event) => setSelected(event.target.value)}>
        {directory.shelters.map((shelter) => <option value={shelter.directoryCode} key={shelter.directoryCode}>
          {shelter.directoryCode} · {shelter.label}
        </option>)}
      </select></label>
      <p className="meta">Published category · {entry.publishedPurpose}</p>
      {entry.categoryRestriction && <p className="source-note">{entry.categoryRestriction}</p>}
      <dl className="source-data">
        <div><dt>Listed capacity</dt><dd>{numberOrUnknown(entry.listedCapacity)}</dd></div>
        <div><dt>Revised capacity</dt><dd>{numberOrUnknown(entry.revisedCapacity)}</dd></div>
        <div><dt>Reported occupancy</dt><dd>{numberOrUnknown(entry.observation.occupancy)}</dd></div>
      </dl>
      <p className="meta">Observation · {new Date(entry.observation.date + "T12:00:00Z").toLocaleDateString("en-IN", {
        day: "numeric", month: "long", year: "numeric", timeZone: "Asia/Kolkata",
      })} · {titleFor(entry.observation.shift)}</p>
      <p className="source-note"><strong>Current availability unknown.</strong> This record cannot confirm space for a family of four.</p>
      {!directory.synthetic && <div className="meta">
        <p><a href={directory.directoryUrl} target="_blank" rel="noreferrer">DUSIB directory</a> · Retrieved {retrievedAt(directory.directoryRetrievedAt)}</p>
        <p><a href={directory.occupancyUrl} target="_blank" rel="noreferrer">Dated occupancy report</a> · Retrieved {retrievedAt(directory.occupancyRetrievedAt)}</p>
      </div>}
    </>}
  </section>;
}

const eventLabels: Record<string, string> = {
  CREATE_GROUP: "Request opened", UPDATE_OFFER: "Offer updated", WITHDRAW_OFFER: "Offer withdrawn",
  APPROVE_PLAN: "Plan reserved", ACCEPT_REFERRAL: "Caretaker accepted", DEPART_REFERRAL: "Departure confirmed",
  CONFIRM_ARRIVAL: "Arrival confirmed", RECONCILE_EXPIRY: "Expired holds released",
  REFUSE_ARRIVAL: "Arrival needs review", DECLINE_REFERRAL: "Caretaker declined", CANCEL_GROUP: "Request cancelled",
};

function EventPanel({ history }: { history: History | null }) {
  return <section className="panel">
    <h2>Recent events</h2>
    {history?.events.length ? <ol className="event-list">
      {[...history.events].reverse().slice(0, 6).map((event) => <li key={event.version}>
        <strong>{eventLabels[event.operation] ?? titleFor(event.operation)}</strong>
        <span>{ist(event.occurredAt)} · v{event.version}</span>
        {event.changes.some((change) => change.groupId) && <span>{event.changes.filter((change) => change.groupId)
          .map((change) => `Case ${caseName(change.groupId!)}${change.nextStatus ? ` · ${statusLabel[change.nextStatus]}` : ""}`).join(", ")}</span>}
      </li>)}
    </ol> : <Empty>No recorded changes for this run.</Empty>}
  </section>;
}

function RecoveryPanel({ board, history }: { board: Board; history: History | null }) {
  const latest = new Map<string, { site?: string; reason: string; time: string; status: "OPEN" | "REVIEW" }>();
  for (const event of history?.events ?? []) {
    if (event.version > board.version) continue;
    const withdrawalReason = event.changes.find((change) => change.withdrawalReason)?.withdrawalReason;
    for (const change of event.changes) {
      if (!change.groupId) continue;
      latest.delete(change.groupId);
      if (change.reason && (change.nextStatus === "OPEN" || change.nextStatus === "REVIEW")) {
        latest.set(change.groupId, { site: change.shelterId, time: event.occurredAt, status: change.nextStatus,
          reason: [change.reason, withdrawalReason].filter(Boolean).map((reason) => titleFor(reason!)).join(" · ") });
      }
    }
  }
  const affected = [...latest].filter(([id, item]) => board.groups[id]?.status === item.status);
  if (!affected.length) return null;
  const unaffected = Object.entries(board.groups).filter(([id, group]) => !latest.has(id) && group.referral &&
    ["HELD", "ACCEPTED", "IN_TRANSIT", "REVIEW", "ARRIVED"].includes(group.status));
  return <section className="panel" data-testid="recovery-panel">
    <h2>What changed?</h2>
    <ul className="case-list">
      {affected.map(([id, item]) => <li key={id} className="case-row">
        <CaseHeader id={id} group={board.groups[id]} />
        <span>{item.site && `${siteName(item.site)} · `}{item.reason} · {ist(item.time)}</span>
        {board.groups[id].createdAt && <span className="meta">Original request · {ist(board.groups[id].createdAt!)}</span>}
        <p>{item.status === "REVIEW" ?
          "Coordinator: contact the family and caretaker. Keep the existing places committed until they confirm the outcome." :
          "Coordinator: check for current space. A fresh reservation and caretaker acceptance are required before departure."}</p>
      </li>)}
    </ul>
    {unaffected.length > 0 && <p className="meta">Other commitments still on the board · {unaffected.map(([id, group]) =>
      `Case ${caseName(id)} · ${group.size} at ${siteName(group.referral!.shelterId)} · ${statusLabel[group.status]}`).join("; ")}</p>}
  </section>;
}

export function CoordinatorView(props: ViewProps & { plan: Plan | null; history: History | null }) {
  const { board, now, blocked, plan: preview, history, write } = props;
  const [method, setMethod] = useState<Method>("raahat");
  const [selected, select] = useState("");
  // An empty preview can have no deadline. It still explains hard exclusions.
  const plan = preview && preview.version === board.version &&
    preview.expiryCleanupPending === board.expiryCleanupPending &&
    (preview.validUntil === null ? !preview.assignments.length : !past(preview.validUntil, now)) ? preview : null;
  const comparison = plan?.comparisons[method];
  const queues = Object.entries(board.groups);
  const pending = (comparison?.pendingGroupIds ?? []).map((groupId) => {
    const known = plan?.pending.find((group) => group.groupId === groupId);
    if (known) return known;
    // Only a comparison method left this case waiting. Use the preview's clock.
    const requested = board.groups[groupId]?.createdAt;
    const elapsed = requested && plan ? Date.parse(plan.serverTime) - Date.parse(requested) : NaN;
    const waitSeconds = Number.isFinite(elapsed) ? Math.max(0, Math.floor(elapsed / 1000)) : null;
    return { groupId, waitSeconds, olderWaitAlert: waitSeconds != null && waitSeconds >= 900 };
  });
  // The API orders pending IDs by the original request time, then group ID.
  const oldest = pending[0];
  const selectedId = board.groups[selected] ? selected : plan?.pending[0]?.groupId ?? queues[0]?.[0];
  const shortlisted = selectedId ? plan?.eligibility[selectedId] : undefined;
  const waiting = pending.find((group) => group.groupId === selectedId);
  const proposed = comparison?.assignments.find((group) => group.groupId === selectedId);
  const fairness = method === "raahat" ? plan?.pending.filter((group) => group.olderWaitAlert) ?? [] : [];
  const review = queues.filter(([, group]) => group.status === "REVIEW").length;
  const alerts = review + pending.filter((group) => group.olderWaitAlert).length;
  const canApprove = !blocked && !board.expiryCleanupPending && method === "raahat" && Boolean(plan?.assignments.length);
  const delta = method === "raahat" ? null : plan?.tradeOffs[method];
  const pendingPeople = queues.reduce((total, [, group]) => total + (group.status === "OPEN" ? group.size : 0), 0);
  const arrivedPeople = queues.reduce((total, [, group]) => total + (group.status === "ARRIVED" ? group.size : 0), 0);
  const committedPeople = queues.reduce((total, [, group]) =>
    total + (["HELD", "ACCEPTED", "IN_TRANSIT", "REVIEW"].includes(group.status) ? group.size : 0), 0);

  return <div className="coordinator">
    <dl className="metrics overview">
      <div><dt>People requested</dt><dd>{comparison?.peopleRequested ?? pendingPeople}</dd></div>
      <div><dt>People proposed</dt><dd>{comparison?.peopleProposed ?? "—"}</dd></div>
      <div><dt>People waiting</dt><dd>{comparison?.peopleWaiting ?? pendingPeople}</dd></div>
      <div><dt>Case alerts</dt><dd>{alerts}</dd></div>
    </dl>
    <p className="meta strip-note">Open queue · {committedPeople} active commitments · {arrivedPeople} confirmed arrivals</p>
    <div className="role-grid coordinator-grid">
      <div className="stack">
        <section className="panel plan">
          <div className="spread"><h2>Allocation plan</h2><span className="badge neutral">Board v{board.version}</span></div>
          {oldest && <p className="meta" data-testid="oldest">Oldest pending · Case {caseName(oldest.groupId)} · {waitLabel(oldest.waitSeconds)}</p>}
          {board.expiryCleanupPending ? <div className="notice info">
            <p>One or more holds expired. Record the releases before approving a fresh preview.</p>
            <button type="button" className="secondary" disabled={blocked} onClick={() => void write("reconcile", "POST", {
              expectedVersion: board.version,
            }, "Expiry reconciliation")}>Release expired holds</button>
          </div> : null}
          {plan && !plan.assignments.length && pendingPeople > 0 && <div className="notice info">
            <strong>No confirmed placement available</strong>
            <p>Ask the relevant caretaker for a current offer that fits the whole group.</p>
          </div>}
          {preview && !plan && <p className="notice error">The preview expired or changed. Refresh before approving.</p>}
          {plan && comparison ? <details className="comparison" open>
            <summary>Why this allocation?</summary>
            <div className="method-options" role="group" aria-label="Compare allocation methods">
              {methods.map((item) => <button key={item.id} type="button" className="secondary"
                aria-pressed={method === item.id} onClick={() => setMethod(item.id)}>{item.name}</button>)}
            </div>
            <p className="method-summary" data-testid="comparison-summary">
              <strong>{comparison.peopleProposed}/{comparison.peopleRequested}</strong> people proposed
              {` · ${comparison.groupsWaiting} ${comparison.groupsWaiting === 1 ? "group" : "groups"} waiting`}
            </p>
            {delta && <p className="meta">{delta.sameAssignments ? "Same assignments as Raahat." :
              delta.additionalPeople === 0 ? "Ties Raahat on people proposed. Assignments can differ." :
                `Raahat proposes places for ${delta.additionalPeople} more people in this batch.`}</p>}
            {delta?.changedAssignments.length ? <ul className="plan-changes">
              {delta.changedAssignments.map((item) => <li key={item.groupId}>
                Case {caseName(item.groupId)} · {item.fromShelterId ? siteName(item.fromShelterId) : "Waiting"} → {item.toShelterId ? siteName(item.toShelterId) : "Waiting"}
                {item.fromDistanceMetres != null && item.toDistanceMetres != null &&
                  ` · ${item.fromDistanceMetres} m → ${item.toDistanceMetres} m`}
              </li>)}
            </ul> : null}
            <Segments board={board} plan={plan} result={comparison} now={now} />
          </details> : <Empty>Refresh the board to load a comparison.</Empty>}
          {fairness.map((group) => <div key={group.groupId} className="notice warning" data-testid="fairness">
            <strong>Case {caseName(group.groupId)} is still waiting · {waitLabel(group.waitSeconds)}</strong>
            <p>{group.verifiedTradeOff?.objective === "WHOLE_GROUP_COUNT" ?
              `Both options fit ${group.verifiedTradeOff.peopleInEitherOption} people. This proposal serves ${group.verifiedTradeOff.newerGroupIds.length} newer groups and leaves this family waiting.` :
              group.eligibleShelterIds.length ? "This group fits a current offer and remains pending in the proposed plan." :
                "No current offer fits this group. Review the shelter exclusions and request an updated offer."}</p>
            <button className="secondary" type="button" onClick={() => select(group.groupId)}>Review pending family</button>
          </div>)}
          {(!props.replay || (canApprove && method === "raahat")) && <button type="button" disabled={!canApprove} onClick={() => {
            if (plan && method === "raahat") void write("plans/approve", "POST", {
              expectedVersion: plan.version, fingerprint: plan.fingerprint,
            }, "Reservation");
          }}>Approve Raahat plan</button>}
          {method !== "raahat" && !props.replay && <p className="meta">Comparison only · Select Raahat to approve.</p>}
        </section>
        <section className="panel">
          <h2>Trial shelters</h2>
          {Object.entries(board.shelters).length ? <ul className="case-list">
            {Object.entries(board.shelters).map(([id, site]) => <li key={id} className="case-row" data-board-site={id}>
              <div className="spread"><h3>{siteName(id)}</h3><Freshness site={site} now={now} /></div>
              <p>{site.offeredTotal == null ? "Current total unknown" : `${site.offeredTotal} offered`} · {site.committedPlaces ?? 0} committed · {
                site.validUntil && past(site.validUntil, now) ? 0 : site.usablePlaces ?? 0} usable</p>
              {site.validUntil && <p className="meta">Offer expiry · {ist(site.validUntil)}</p>}
            </li>)}
          </ul> : <Empty>No trial shelters configured.</Empty>}
        </section>
      </div>
      <div className="stack">
        <section className="panel">
          <h2>Request queue</h2>
          {queues.length ? <>
            <ul className="queue">
              {queues.map(([id, group]) => <li key={id}>
                <button className="secondary" type="button" aria-pressed={selectedId === id} onClick={() => select(id)}>
                  {caseName(id)} · {group.size} people
                </button>
              </li>)}
            </ul>
            {selectedId && board.groups[selectedId] && <div className="case-row" key={selectedId}>
              <CaseHeader id={selectedId} group={board.groups[selectedId]} />
              {proposed && <p className="meta">Proposed at {siteName(proposed.shelterId)}</p>}
              {waiting && shortlisted && <p className="meta">{waitLabel(waiting.waitSeconds)} · {
                Object.values(shortlisted).some((site) => site.eligible) ? "Eligible, waiting in this plan" : "No confirmed placement available"}</p>}
              {board.groups[selectedId].referral && <p>{siteName(board.groups[selectedId].referral!.shelterId)}</p>}
              <Actions {...props} id={selectedId} include={["depart", "cancel"]} />
              {shortlisted && <details open>
                <summary>Eligibility by shelter</summary>
                <ul className="eligibility">
                  {Object.entries(shortlisted).map(([id, site]) => <li key={id}>
                    <strong>{siteName(id)}</strong> · {site.eligible ? "Eligible" :
                      site.reason === "INSUFFICIENT_PLACES" && site.usablePlaces === 0 ? "No usable places" :
                        titleFor(site.reason ?? "Unavailable")}
                    <span>{numberOrUnknown(site.category)} · {site.distanceMetres == null ? "distance unknown" : `${site.distanceMetres} m`}
                      {` · ${site.usablePlaces} usable before allocation`}
                      {site.offerAgeSeconds != null && ` · offer age ${waitLabel(site.offerAgeSeconds)}`}</span>
                  </li>)}
                </ul>
              </details>}
            </div>}
          </> : <Empty>No family requests in this run.</Empty>}
        </section>
        <RecoveryPanel board={board} history={history} />
        <DirectoryPanel board={board} />
        <EventPanel history={history} />
        {!props.replay && <RequestForm {...props} />}
      </div>
    </div>
  </div>;
}
