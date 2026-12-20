export type Role = "COORDINATOR" | "VOLUNTEER" | "CARETAKER";
export type Status = "OPEN" | "HELD" | "ACCEPTED" | "IN_TRANSIT" | "REVIEW" | "ARRIVED" | "CANCELLED";
export type Action = "accept" | "decline" | "depart" | "arrive" | "cancel" | "refuse_arrival";
export type Method = "nearestFirst" | "bestFit" | "raahat";
export type Invitation = { run: string; token: string };
export type Group = {
  size: number; requirement: string; status: Status; createdAt?: string; landmarkId?: string;
  expiryCleanupPending?: boolean; reviewReason?: string; travelLandmark?: string;
  referral?: { referralId: string; shelterId: string; holdUntil?: string };
};
export type Site = {
  category: string; offerStatus?: string; offerId?: string | null; validUntil?: string; confirmedAt?: string;
  freshness?: "UNKNOWN" | "CONFIRMED" | "EXPIRING" | "STALE" | "WITHDRAWN";
  offeredTotal?: number | null; committedPlaces?: number; usablePlaces?: number;
  shortfallPlaces?: number; reviewReason?: string | null;
};
export type Directory = {
  snapshotId: string; directoryUrl: string; occupancyUrl: string;
  synthetic?: boolean; directoryRetrievedAt?: string | null; occupancyRetrievedAt?: string | null;
  shelters: {
    directoryCode: string; label: string; publishedPurpose: string; listedCapacity: number | null;
    revisedCapacity: number | null; currentAvailability: string; categoryRestriction?: string | null;
    observation: { date: string; shift: string; occupancy: number | null };
  }[];
};
export type Board = {
  version: number; role: Role; requestId: string; serverTime: string; expiryCleanupPending: boolean;
  groups: Record<string, Group>; shelters: Record<string, Site>; requestLandmarks?: string[];
  permittedActions: Record<string, Action[]>; directory?: Directory | null;
};
export type Assignment = { groupId: string; shelterId: string; size: number; distanceMetres?: number | null };
export type Allocation = {
  assignments: Assignment[]; pendingGroupIds: string[]; peopleRequested: number; peopleProposed: number;
  peopleWaiting: number; groupsProposed: number; groupsWaiting: number;
  sites: Record<string, {
    offeredTotal: number | null; committedPlaces: number; usablePlaces: number; shortfallPlaces: number | null;
    offerState: string; freeRemainder: number; proposedGroups: { groupId: string; size: number }[];
  }>;
};
export type PendingGroup = {
  groupId: string; size: number; waitSeconds: number | null; olderWaitAlert: boolean;
  reason: string; eligibleShelterIds: string[];
  verifiedTradeOff: { objective: string; shelterId: string; newerGroupIds: string[]; peopleInEitherOption: number } | null;
};
export type Plan = {
  version: number; serverTime: string; fingerprint: string; validUntil: string | null; assignments: Assignment[];
  comparisons: Record<Method, Allocation>; pending: PendingGroup[]; expiryCleanupPending: boolean;
  eligibility: Record<string, Record<string, {
    category: string | null; distanceMetres: number | null; usablePlaces: number;
    offerAgeSeconds: number | null; eligible: boolean; reason: string | null;
  }>>;
  tradeOffs: Record<Exclude<Method, "raahat">, {
    additionalPeople: number; additionalGroups: number; sameAssignments: boolean;
    changedAssignments: {
      groupId: string; fromShelterId: string | null; toShelterId: string | null;
      fromDistanceMetres: number | null; toDistanceMetres: number | null;
    }[];
  }>;
};
export type History = {
  events: { version: number; requestId: string; occurredAt: string; operation: string;
    changes: { groupId?: string; shelterId?: string; priorStatus?: Status; nextStatus?: Status; reason?: string;
      withdrawalReason?: string }[] }[];
  throughVersion: number; nextAfterVersion: number | null;
};
export type Receipt = { resultingVersion: number; replayed: boolean; outcome: { groupId?: string }; originalRequestId: string };
export type Write = {
  path: string; method: "POST" | "PUT"; body: Record<string, string | number>;
  key: string; label: string;
};
export type RunWrite = (path: string, method: Write["method"], body: Write["body"], label: string) => Promise<void>;
export type OfferReview = { path: string; body: Write["body"] };

const invitationStorage = "raahat-invitation";
export const apiUrl = import.meta.env.VITE_API_URL?.replace(/\/$/, "");
export const roleLabel: Record<Role, string> = { COORDINATOR: "Coordinator", VOLUNTEER: "Volunteer", CARETAKER: "Caretaker" };
export const statusLabel: Record<Status, string> = {
  OPEN: "Waiting", HELD: "Reserved", ACCEPTED: "Accepted", IN_TRANSIT: "Departed",
  REVIEW: "Manual review", ARRIVED: "Arrived", CANCELLED: "Cancelled",
};
export const actionLabel: Record<Action, string> = {
  accept: "Accept", decline: "Decline", depart: "Request departure", arrive: "Confirm arrival",
  cancel: "Cancel request", refuse_arrival: "Report refusal",
};
export const reasons: Record<string, string> = {
  NO_CONFIRMED_OFFER: "No confirmed offer", OFFER_EXPIRED: "Offer expired", OFFER_WITHDRAWN: "Offer withdrawn",
  OFFER_REDUCED: "Offer reduced", SITE_REVIEW: "Site under review", PROTECTED_SHORTFALL: "Protected places exceed the new offer",
  REFERRAL_REVIEW: "An arrival needs review", CATEGORY_RESTRICTED: "Category restricted", CATEGORY_MISMATCH: "Different category",
  INSUFFICIENT_PLACES: "Too few places together", OFFER_PREVIOUSLY_DECLINED: "Caretaker declined this offer for this group",
  HOLD_EXPIRED: "Hold expired", AT_CAPACITY: "Shelter at capacity", SITE_UNSAFE: "Site unavailable for safety",
  SITE_CLOSED: "Site closed", UNABLE_TO_ADMIT: "Unable to admit", OTHER: "Other operational reason",
};

export const titleFor = (value: string) => reasons[value] ?? value.toLowerCase().replaceAll("_", " ");
export const siteName = (id: string) => `Shelter ${id}`;
export const caseName = (id: string) => id.startsWith("group-") ? id.slice(6, 14).toUpperCase() : id;
export const landmarkLabel = (id: string) => id.replaceAll("-", " ").replace(/^./, (char) => char.toUpperCase());
export const ist = (date: string) => `${new Date(date).toLocaleTimeString("en-IN", {
  timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", second: "2-digit",
})} IST`;
export const past = (date: string | null | undefined, now: number) => !date || !Number.isFinite(Date.parse(date)) || Date.parse(date) <= now;
export const waitLabel = (seconds: number | null) => seconds == null ? "Wait time unknown" :
  seconds < 60 ? "Less than 1 min" : `${Math.floor(seconds / 60)} min`;
export const remaining = (date: string, now: number) => {
  const seconds = Math.max(0, Math.ceil((Date.parse(date) - now) / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
};

export function openInvitation(): Invitation | null {
  const hash = new URLSearchParams(location.hash.slice(1));
  try {
    if (hash.has("token") || hash.has("run")) {
      const value = { run: hash.get("run") ?? "", token: hash.get("token") ?? "" };
      history.replaceState(null, "", location.pathname + location.search);
      const saved = sessionStorage.getItem(invitationStorage);
      const different = saved !== JSON.stringify(value);
      sessionStorage.removeItem(invitationStorage);
      if (different) {
        sessionStorage.removeItem("raahat-command");
        sessionStorage.removeItem("raahat-offer-review");
      }
      if (!validInvite(value)) return null;
      sessionStorage.setItem(invitationStorage, JSON.stringify(value));
      return value;
    }
    const saved = sessionStorage.getItem(invitationStorage);
    const value = saved ? JSON.parse(saved) : null;
    return validInvite(value) ? value : null;
  } catch {
    return null;
  }
}

function validInvite(value: Invitation | null): value is Invitation {
  return Boolean(value && /^[\w-]{1,64}$/.test(value.run) && /^[\w-]{32,128}$/.test(value.token));
}

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, message: string) { super(message); }
}

export async function readApi<T>(invite: Invitation, path: string, command?: Write, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`${apiUrl}/v1/runs/${encodeURIComponent(invite.run)}/${path}`, {
    method: command?.method ?? "GET",
    headers: command ? {
      Authorization: `Bearer ${invite.token}`, "Content-Type": "application/json", "Idempotency-Key": command.key,
    } : { Authorization: `Bearer ${invite.token}` },
    body: command ? JSON.stringify(command.body) : undefined,
    signal, cache: "no-store",
  });
  const payload = await res.json();
  if (!res.ok) throw new ApiError(res.status, payload?.code ?? "", payload?.message ?? "The service rejected this request.");
  return payload as T;
}

export function actionAvailable(board: Board, id: string, action: Action, now: number) {
  if (!board.permittedActions[id]?.includes(action)) return false;
  if (action !== "accept" && action !== "depart") return true;
  const referral = board.groups[id]?.referral;
  return Boolean(referral && !past(referral.holdUntil, now) && !past(board.shelters[referral.shelterId]?.validUntil, now));
}
