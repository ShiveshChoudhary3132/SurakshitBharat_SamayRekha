import { apiFetch } from "./api";
/** Shared bits for human review: reviewer name, POST helper, the re-propagation diff type. */

export type ReviewState = { state: "ACCEPTED" | "REJECTED" | "DISMISSED"; reviewer: string;
  reason: string | null; ledger_id: number; ts: string };

export type MovedEvent = { event_id: number; file: string; locator: string; raw: string; kind: string;
  device: string | null; before: [number, number]; after: [number, number]; class_before: string;
  class_after: string; delta_ms: number; width_delta_ms: number };

export type Diff = {
  events_total: number;
  moved: MovedEvent[];
  moved_groups: { file: string; delta_ms: number; width_delta_ms: number; count: number }[];
  reclassified: number;
  devices: { label: string; before: DevClock | null; after: DevClock }[];
  findings_added: { rule_id: string; title: string; status: string; module: string }[];
  findings_removed: { rule_id: string; title: string; status: string; module: string }[];
};
type DevClock = { offset_ms: number | null; sigma_ms: number | null; anchors: number };

export type ReviewResult = { ledger_entry: { id: number; action: string; entry_hash: string }; diff?: Diff };

const KEY = "sr_reviewer";

export function getReviewer(): string {
  if (typeof window === "undefined") return "IO-demo";
  return window.localStorage.getItem(KEY) || "IO-demo";
}

export function setReviewer(name: string) {
  window.localStorage.setItem(KEY, name);
}

/** Readable message from a FastAPI error body: `detail` is a string for HTTPException, but a
 *  list of {loc, msg} objects for request-validation (422) errors. */
export function apiError(body: any, fallback: string): string {
  const d = body?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => `${(x?.loc ?? []).slice(1).join(".") || "request"}: ${x?.msg ?? x}`).join("; ");
  return fallback;
}

/** fetch + JSON with a readable Error on a non-2xx status or an unreachable backend. */
export async function apiJson<T = any>(url: string, init?: RequestInit): Promise<T> {
  const r = await apiFetch(url, init);
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error(apiError(data, `${r.status} ${r.statusText}`));
  if (data === null) throw new Error(`${r.status}: response was not JSON`);
  return data;
}

export const postJson = <T = any>(url: string, body: object) =>
  apiJson<T>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export async function postReview(path: string, body: object, query = ""): Promise<ReviewResult> {
  return postJson<ReviewResult>(`/api/review/${path}${query}`, body);
}

export const MIN_REASON = 10;

export function fmtDelta(ms: number): string {
  if (ms === 0) return "0 s";
  const sign = ms > 0 ? "+" : "−";
  let s = Math.round(Math.abs(ms) / 1000);
  const h = Math.floor(s / 3600); s -= h * 3600;
  const m = Math.floor(s / 60); s -= m * 60;
  return sign + [h ? `${h} h` : "", m ? `${m} m` : "", s || (!h && !m) ? `${s} s` : ""].filter(Boolean).join(" ");
}
