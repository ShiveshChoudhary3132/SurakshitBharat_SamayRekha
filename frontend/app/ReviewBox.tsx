"use client";

import { useState } from "react";
import { Diff, MIN_REASON, ReviewState, getReviewer, postReview, setReviewer } from "./review";
import { EventRow } from "./types";

const CORRECTABLE = new Set(["NAIVE_ASSUMED_IST", "UNKNOWN", "TZ_INFERRED"]);
const OFFSETS = ["+05:30", "+00:00", "+04:00", "+05:45", "+07:00", "+08:00", "-05:00"];

/** Accept / Reject / Correct for one event. Every action is a ledger entry; Reject and Correct
 *  re-run the analysis and hand back the diff. */
export default function ReviewBox({ event, onDone }:
  { event: EventRow; onDone: (diff: Diff | null) => void }) {
  const [mode, setMode] = useState<null | "reject" | "correct">(null);
  const [reviewer, setRev] = useState(getReviewer());
  const [reason, setReason] = useState("");
  const [offset, setOffset] = useState("+05:30");
  const [custom, setCustom] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const review: ReviewState | undefined = event.payload.review;
  const parsedClass: string = event.payload.parsed?.provenance_class ?? event.provenance_class;
  const correctable = CORRECTABLE.has(parsedClass);
  const corrected: string | undefined = event.payload.tz_correction;

  async function send(fn: () => Promise<{ diff?: Diff }>) {
    setBusy(true);
    setErr(null);
    try {
      setReviewer(reviewer);
      const r = await fn();
      setMode(null);
      setReason("");
      onDone(r.diff ?? null);
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  }
  const ev = (action: string, why?: string) =>
    send(() => postReview("event", { event_id: event.id, action, reviewer, reason: why ?? null }));
  const tz = (off: string | null, why: string) =>
    send(() => postReview("source-tz", { source_id: event.source_id, offset: off, reviewer, reason: why },
      `?case_id=${encodeURIComponent(event.case_id)}`));

  const short = reason.trim().length < MIN_REASON;
  return (
    <div className="review-box">
      {review && (
        <div className={`review-state ${review.state.toLowerCase()}`}>
          <b>{review.state}</b> by {review.reviewer} · ledger #{review.ledger_id}
          {review.reason && <> · “{review.reason}”</>}
          <button className="link" disabled={busy} onClick={() => ev("REOPEN")}>reopen</button>
        </div>
      )}
      {corrected && (
        <div className="review-state corrected">
          <b>Time zone corrected</b>: {corrected}
          <button className="link" disabled={busy}
                  onClick={() => tz(null, "revert to the file's own reading")}>revert</button>
        </div>
      )}

      <div className="review-buttons">
        <label className="muted">Reviewer{" "}
          <input className="reviewer" value={reviewer} onChange={(e) => setRev(e.target.value)} />
        </label>
        <button disabled={busy || review?.state === "ACCEPTED"} onClick={() => ev("ACCEPT")}>Accept</button>
        <button disabled={busy || review?.state === "REJECTED"}
                onClick={() => setMode(mode === "reject" ? null : "reject")}>Reject</button>
        <button disabled={busy || !correctable}
                title={correctable ? "Declare the time zone this file's times were written in"
                  : "This file states its own offset; it is not overridden here"}
                onClick={() => setMode(mode === "correct" ? null : "correct")}>Correct</button>
      </div>

      {mode === "reject" && (
        <div className="review-form">
          <div className="muted">Rejecting removes this row from clock anchors, rules and the money trail, then
            re-runs the analysis. The reason is written to the custody ledger.</div>
          <textarea rows={2} placeholder="Why is this row wrong? (required)" value={reason}
                    onChange={(e) => setReason(e.target.value)} />
          <button disabled={busy || short} onClick={() => ev("REJECT", reason)}>
            {busy ? "Re-running…" : "Reject and re-run"}</button>
          {short && <span className="muted"> at least {MIN_REASON} characters</span>}
        </div>
      )}
      {mode === "correct" && (
        <div className="review-form">
          <div className="muted">
            Declare the zone <b>{event.file_name}</b> was written in. It applies to every time in that file; the
            clocks are re-solved and you get a diff of what moved. It stays amber (TZ_INFERRED, ±1 h): a declared
            zone is still not a stated offset.
          </div>
          <label>Offset{" "}
            <select value={offset} onChange={(e) => setOffset(e.target.value)}>
              {OFFSETS.map((o) => <option key={o} value={o}>UTC{o}{o === "+05:30" ? " (IST)" : ""}</option>)}
              <option value="custom">other…</option>
            </select>
            {offset === "custom" && <input className="reviewer" placeholder="+03:00" value={custom}
                                           onChange={(e) => setCustom(e.target.value)} />}
          </label>
          <textarea rows={2} placeholder="Basis for this zone, e.g. device settings screenshot (required)"
                    value={reason} onChange={(e) => setReason(e.target.value)} />
          <button disabled={busy || short || (offset === "custom" && !custom.trim())}
                  onClick={() => tz(offset === "custom" ? custom.trim() : offset, reason)}>
            {busy ? "Re-running…" : "Apply and re-run"}</button>
          {short && <span className="muted"> at least {MIN_REASON} characters</span>}
        </div>
      )}
      {err && <div className="error">{err}</div>}
    </div>
  );
}
