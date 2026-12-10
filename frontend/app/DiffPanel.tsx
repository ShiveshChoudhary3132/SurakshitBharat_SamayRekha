"use client";

import { useEffect, useRef } from "react";
import { STATUS_TONE } from "./FindingsPanel";
import { activate } from "./a11y";
import { Diff, fmtDelta } from "./review";
import { fmtIst, fmtOffset } from "./types";

const clock = (c: { offset_ms: number | null; sigma_ms: number | null; anchors: number } | null) =>
  !c ? "none" : c.offset_ms === null ? `unknown (${c.anchors} anchors)`
    : `${fmtOffset(c.offset_ms)} ± ${((c.sigma_ms ?? 0) / 1000).toFixed(1)} s (${c.anchors} anchors)`;

/** What a review decision changed after the whole analysis was re-run. */
export default function DiffPanel({ diff, onClose, onShowEvent }:
  { diff: Diff; onClose: () => void; onShowEvent: (id: number) => void }) {
  const nothing = !diff.moved.length && !diff.devices.length && !diff.findings_added.length
    && !diff.findings_removed.length && !diff.reclassified;
  const closeBtn = useRef<HTMLButtonElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    // Modal: move focus into it, close on Escape, give focus back to where it was.
    const before = document.activeElement as HTMLElement | null;
    closeBtn.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") closeRef.current(); };
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); before?.focus?.(); };
  }, []);
  return (
    <div className="overlay" onClick={onClose}>
      <div className="diff-panel" role="dialog" aria-modal="true" aria-labelledby="diff-title"
           onClick={(e) => e.stopPropagation()}>
        <header>
          <h3 id="diff-title">Re-propagated: {diff.moved.length} of {diff.events_total} events moved</h3>
          <button ref={closeBtn} className="link" onClick={onClose}>close ✕</button>
        </header>
        {nothing && <p>Nothing changed: no event moved by 1 s or more, no clock and no finding changed.</p>}
        {diff.reclassified > 0 && <p className="muted">{diff.reclassified} event(s) changed time-zone class.</p>}

        {diff.moved_groups.length > 0 && (
          <>
            <h4>Moved</h4>
            <table className="checks">
              <thead><tr><th>File</th><th>Events</th><th>Moved by</th><th>Width change</th></tr></thead>
              <tbody>
                {diff.moved_groups.map((g, i) => (
                  <tr key={i}><td>{g.file}</td><td>{g.count}</td><td><b>{fmtDelta(g.delta_ms)}</b></td>
                    <td>{fmtDelta(g.width_delta_ms)}</td></tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        {diff.devices.length > 0 && (
          <>
            <h4>Clocks</h4>
            {diff.devices.map((d) => (
              <div key={d.label} className="muted"><b>{d.label}</b>: {clock(d.before)} → {clock(d.after)}</div>
            ))}
          </>
        )}
        {(diff.findings_added.length > 0 || diff.findings_removed.length > 0) && (
          <>
            <h4>Findings</h4>
            {diff.findings_added.map((f, i) => (
              <div key={`a${i}`}>+ <span className={`badge tone-${STATUS_TONE[f.status]}`}>{f.status}</span>{" "}
                <code>{f.rule_id}</code> {f.title}</div>
            ))}
            {diff.findings_removed.map((f, i) => (
              <div key={`r${i}`} className="removed">− <code>{f.rule_id}</code> {f.title}</div>
            ))}
          </>
        )}
        {diff.moved.length > 0 && (
          <>
            <h4>Events moved <span className="muted">(largest first{diff.moved.length > 60 ? ", first 60" : ""})</span></h4>
            <table className="checks">
              <thead><tr><th>Source</th><th>Raw</th><th>Before (IST)</th><th>After (IST)</th><th>Δ</th></tr></thead>
              <tbody>
                {diff.moved.slice(0, 60).map((m) => (
                  <tr key={m.event_id} className="clickable" {...activate(() => onShowEvent(m.event_id), undefined)}>
                    <td>{m.file} <code>{m.locator}</code></td>
                    <td><code>{m.raw}</code></td>
                    <td>{fmtIst(Math.floor((m.before[0] + m.before[1]) / 2))}</td>
                    <td>{fmtIst(Math.floor((m.after[0] + m.after[1]) / 2))}</td>
                    <td><b>{fmtDelta(m.delta_ms)}</b></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        <p className="muted">The decision is in the custody ledger; Reopen or Revert undoes it the same way.</p>
      </div>
    </div>
  );
}
