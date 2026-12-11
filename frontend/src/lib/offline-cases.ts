/**
 * NFR-04: cases captured while the connection is down wait in this browser and are
 * sent automatically once it is back. Kept per user in localStorage so a closed tab
 * or a reload (once the app opens again) does not lose them.
 */
import { api, ApiError } from "./api";
import type { Ticket } from "./types";

export type QueuedCase = {
  key: string;
  queued_at: string;
  body: Record<string, unknown>;
  /** Files are not kept offline; the user is told how many to attach later. */
  skipped_files: number;
  last_error?: string;
};

export type FlushResult = { sent: Ticket[]; asDraft: Ticket[]; remaining: number };

export const OFFLINE_EVENT = "isms:offline-cases";
const storageKey = (userId: number) => `isms:offline-cases:${userId}`;

/** fetch() rejects with a TypeError when the network (or the app server) cannot be reached. */
export function isNetworkError(error: unknown) {
  return (
    !(error instanceof ApiError) &&
    (error instanceof TypeError || (typeof navigator !== "undefined" && !navigator.onLine))
  );
}

export function queuedCases(userId: number): QueuedCase[] {
  try {
    const raw = localStorage.getItem(storageKey(userId));
    return raw ? (JSON.parse(raw) as QueuedCase[]) : [];
  } catch {
    return [];
  }
}

function store(userId: number, items: QueuedCase[]) {
  if (items.length) localStorage.setItem(storageKey(userId), JSON.stringify(items));
  else localStorage.removeItem(storageKey(userId));
  window.dispatchEvent(new Event(OFFLINE_EVENT));
}

export function enqueueCase(userId: number, body: Record<string, unknown>, skippedFiles: number) {
  const now = new Date();
  const item: QueuedCase = {
    key: `${now.getTime()}-${Math.random().toString(36).slice(2, 8)}`,
    queued_at: now.toISOString(),
    // CAP-10 / BR-04: SLA counts from when the customer reported it, not from when we got signal back.
    body: { ...body, reported_at: body.reported_at ?? now.toISOString() },
    skipped_files: skippedFiles,
  };
  store(userId, [...queuedCases(userId), item]); // throws if storage is full: caller shows the error
  return item;
}

let flushing = false;

/**
 * Send every waiting case in order. A case the server will not publish as-is (for example
 * it now needs a similar-case decision) is kept as a DRAFT instead, so nothing is lost and
 * the user finishes it from "งานของฉัน". Stops at the first network failure.
 */
export async function flushQueuedCases(userId: number): Promise<FlushResult> {
  const result: FlushResult = { sent: [], asDraft: [], remaining: queuedCases(userId).length };
  if (flushing || !result.remaining) return result;
  flushing = true;
  try {
    for (const item of queuedCases(userId)) {
      try {
        let ticket: Ticket;
        try {
          ticket = await api<Ticket>("/tickets", { method: "POST", body: JSON.stringify(item.body) });
          (ticket.status === "DRAFT" ? result.asDraft : result.sent).push(ticket);
        } catch (error) {
          if (!(error instanceof ApiError) || ![400, 409, 422].includes(error.status)) throw error;
          ticket = await api<Ticket>("/tickets", {
            method: "POST",
            body: JSON.stringify({ ...item.body, save_as_draft: true, similarity_feedback_id: null }),
          });
          result.asDraft.push(ticket);
        }
        store(userId, queuedCases(userId).filter((queued) => queued.key !== item.key));
      } catch (error) {
        if (isNetworkError(error)) break;
        // Anything else (session expired, server error): keep it and say why, try again later.
        const message = error instanceof Error ? error.message : "ส่งไม่สำเร็จ";
        store(userId, queuedCases(userId).map((queued) =>
          queued.key === item.key ? { ...queued, last_error: message } : queued));
        if (error instanceof ApiError && error.status === 401) break;
      }
    }
  } finally {
    flushing = false;
  }
  result.remaining = queuedCases(userId).length;
  return result;
}
