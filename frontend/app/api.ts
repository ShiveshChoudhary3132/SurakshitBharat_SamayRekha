/** Where the backend is, and which case every request is about.
 *
 * Locally NEXT_PUBLIC_API_URL is unset: requests go to /api/* on this origin and next.config.js
 * proxies them to the FastAPI service. On a hosted site (Vercel) it is the backend's own URL
 * (e.g. https://samay-rekha-api.onrender.com) and the browser calls it directly, so large uploads
 * do not pass through Vercel's request-size limit.
 */
export const API_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
export const DEMO_CASE = "SBIC/2026/DEMO-01";

let current = DEMO_CASE;
export const setCurrentCase = (c: string) => { current = c; };
export const currentCase = () => current;
export const isUpload = (c: string) => c !== DEMO_CASE;

/** fetch() against the backend, naming the selected case (uploads only; the demo is the default). */
export function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (isUpload(current)) headers.set("X-SR-Case", current);
  return fetch(API_BASE + path, { ...init, headers });
}

/** A URL for an <a href> or <img src>, which cannot carry headers: the case goes in the query. */
export function apiUrl(path: string): string {
  if (!isUpload(current)) return API_BASE + path;
  return `${API_BASE}${path}${path.includes("?") ? "&" : "?"}case=${encodeURIComponent(current)}`;
}
