"use client";

import { useMemo, useState } from "react";
import SourceExcerpt from "./SourceExcerpt";
import OffsetChart from "./OffsetChart";
import { activate } from "./a11y";
import { Anchor, Device, fmtOffset } from "./types";
import { Diff, MIN_REASON, getReviewer, postReview, setReviewer } from "./review";

const RULE_NAMES: Record<string, string> = {
  calllog_cdr: "call log ↔ telco CDR",
  photo_wa_sha: "photo EXIF ↔ WhatsApp attachment",
  photo_mtime_sha: "photo EXIF ↔ file mtime",
  dvr_photo_corr: "DVR motion ↔ photo (corr id)",
  sms_statement: "bank SMS ↔ statement row",
};

function sec(ms: number | null, digits = 1) {
  return ms === null ? "n/a" : `${(ms / 1000).toFixed(digits)} s`;
}

/** "14:22.5", "-14:22.5", "862.5" (seconds) or "1:02:03" -> ms. null if unreadable. */
function parseDuration(t: string): number | null {
  const m = t.trim().replace("−", "-").match(/^([+-])?(\d+(?:\.\d+)?)(?::(\d{1,2}(?:\.\d+)?))?(?::(\d{1,2}(?:\.\d+)?))?$/);
  if (!m) return null;
  const parts = [m[2], m[3], m[4]].filter((x) => x !== undefined).map(Number);
  const secs = parts.reduce((acc, x) => acc * 60 + x, 0);
  return Math.round((m[1] === "-" ? -1 : 1) * secs * 1000);
}

/** "15:24:10" -> ms since midnight */
function parseClock(t: string): number | null {
  const m = t.trim().match(/^(\d{1,2}):(\d{2})(?::(\d{2}(?:\.\d+)?))?$/);
  if (!m) return null;
  return Math.round(((+m[1] * 60 + +m[2]) * 60 + (m[3] ? +m[3] : 0)) * 1000);
}

function ManualOffset({ device, onReviewed }: { device: Device; onReviewed: (d: Diff | undefined) => void }) {
  const isManual = (device.method ?? "").startsWith("MANUAL");
  const [mode, setMode] = useState<"check" | "direct">("check");
  const [shown, setShown] = useState("");
  const [truth, setTruth] = useState("");
  const [direct, setDirect] = useState("");
  const [sigma, setSigma] = useState("2");
  const [reason, setReason] = useState("");
  const [reviewer, setRev] = useState(getReviewer());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  let offset: number | null = null;
  if (mode === "check") {
    const a = parseClock(shown), b = parseClock(truth);
    if (a !== null && b !== null) {
      offset = a - b;
      const day = 86_400_000;  // the two readings were taken together: take the nearer way round midnight
      if (offset > day / 2) offset -= day;
      if (offset < -day / 2) offset += day;
    }
  } else offset = parseDuration(direct);
  const sig = Math.round(parseFloat(sigma) * 1000);
  const ok = offset !== null && sig >= 1 && reason.trim().length >= MIN_REASON && reviewer.trim().length > 0;

  async function send(off: number | null) {
    setBusy(true); setErr(null);
    try {
      setReviewer(reviewer);
      const r = await postReview("clock", { device: device.label, offset_ms: off, sigma_ms: off === null ? null : sig,
                                            reviewer, reason: reason.trim() || null });
      setReason(""); setShown(""); setTruth(""); setDirect("");
      onReviewed(r.diff);
    } catch (e) { setErr(String((e as Error).message ?? e)); }
    finally { setBusy(false); }
  }

  return (
    <div className="manual-offset">
      <h4>Set {device.label} offset by hand</h4>
      <p className="muted small">
        For a clock check made at seizure (what the device showed next to a trusted clock), or another known offset.
        It replaces the solved value for this device, is written to the custody ledger, and is still checked against
        the device&apos;s anchor pairs.
      </p>
      <div className="seg-ctl" role="radiogroup" aria-label="How to enter it">
        <button className={mode === "check" ? "on" : ""} role="radio" aria-checked={mode === "check"} onClick={() => setMode("check")}>From a clock check</button>
        <button className={mode === "direct" ? "on" : ""} role="radio" aria-checked={mode === "direct"} onClick={() => setMode("direct")}>Offset directly</button>
      </div>
      {mode === "check" ? (
        <div className="form-row">
          <label>Device showed<input value={shown} onChange={(e) => setShown(e.target.value)} placeholder="15:24:10" /></label>
          <label>True time<input value={truth} onChange={(e) => setTruth(e.target.value)} placeholder="15:38:32" /></label>
        </div>
      ) : (
        <div className="form-row">
          <label>Offset (device minus true)<input value={direct} onChange={(e) => setDirect(e.target.value)} placeholder="-14:22.5 or -862.5" /></label>
        </div>
      )}
      <div className="form-row">
        <label>± seconds<input value={sigma} onChange={(e) => setSigma(e.target.value)} inputMode="decimal" style={{ width: 70 }} /></label>
        <label>Reviewer<input value={reviewer} onChange={(e) => setRev(e.target.value)} /></label>
      </div>
      <label className="block">Reason
        <textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)}
                  placeholder="e.g. DVR screen photographed beside a network-synced phone at seizure, memo p.2" />
      </label>
      <p className="small">
        {offset !== null ? <>Offset: <b>{fmtOffset(offset)}</b> {offset > 0 ? "(device clock is ahead)" : offset < 0 ? "(device clock is behind)" : ""}</>
          : <span className="muted">Enter both times, or an offset.</span>}
        {reason.trim().length < MIN_REASON && <span className="muted"> · reason: at least {MIN_REASON} characters</span>}
      </p>
      {err && <div className="error">{err}</div>}
      <div className="row-actions">
        <button className="primary" disabled={!ok || busy} onClick={() => send(offset)}>{busy ? "Saving…" : "Use this offset"}</button>
        {isManual && (
          <button className="ghost" disabled={busy || reason.trim().length < MIN_REASON} onClick={() => send(null)}
                  title="Go back to the offset solved from anchor pairs (needs a reason)">Remove manual value</button>
        )}
      </div>
    </div>
  );
}

export default function ClockPanel({ devices, anchors, onReviewed }:
  { devices: Device[]; anchors: Anchor[]; onReviewed: (d: Diff | undefined) => void }) {
  const [dev, setDev] = useState<string | null>(null);
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const shown = useMemo(
    () => anchors.filter((a) => !dev || a.dev_a === dev || a.dev_b === dev),
    [anchors, dev],
  );

  return (
    <div className="clock-layout">
      <section className="clock-left">
        <div className="card flush">
          <OffsetChart devices={devices} picked={dev}
                       onPick={(l) => { setDev(dev === l ? null : l); setAnchor(null); }} />
        </div>
        <table className="grid">
          <thead>
            <tr><th>Device clock</th><th>Offset vs true time</th><th title="Uncertainty of the offset">±</th><th>Anchors</th><th>Method</th></tr>
          </thead>
          <tbody>
            {devices.map((d) => {
              const ref = d.method?.startsWith("REFERENCE");
              const manual = d.method?.startsWith("MANUAL");
              const unknown = d.clock_offset_ms === null;
              return (
                <tr key={d.id} className={dev === d.label ? "sel" : ""} aria-current={dev === d.label ? "true" : undefined}
                    {...activate(() => { setDev(dev === d.label ? null : d.label); setAnchor(null); }, undefined)}>
                  <td><b>{d.label}</b></td>
                  <td>
                    {ref ? <span className="badge tone-solid">reference (0)</span>
                      : unknown ? <span className="badge tone-red">unknown</span>
                      : <span className="badge tone-amber">{fmtOffset(d.clock_offset_ms!)}</span>}
                    {manual && <span className="muted small"> set by hand</span>}
                  </td>
                  <td>{ref ? "0" : unknown ? "unknown" : `± ${sec(d.clock_sigma_ms)}`}</td>
                  <td>{d.anchor_count}</td>
                  <td className="muted">{d.method}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="muted">
          Offset = what the device clock read minus true time, solved by weighted least squares over the
          anchor pairs below with the trusted server clocks (telco and banks) fixed at zero. Fewer than 2 anchors → offset is
          reported unknown, never assumed zero. Click a device to filter its anchors.
        </p>

        <h3>Anchor pairs {dev && <span className="muted">· {dev} only <button className="link" onClick={() => setDev(null)}>show all</button></span>} ({shown.length})</h3>
        <table className="grid anchors">
          <thead>
            <tr><th>Rule</th><th>Event A</th><th>Event B</th><th>A − B</th><th title="Expected delay of the later side (e.g. SMS arrives after the bank posts)">Delay</th><th>Residual</th><th>Used</th></tr>
          </thead>
          <tbody>
            {shown.map((a) => (
              <tr key={a.id} className={(anchor?.id === a.id ? "sel " : "") + (a.used_in_solve ? "" : "unused")}
                  aria-current={anchor?.id === a.id ? "true" : undefined} {...activate(() => setAnchor(a), undefined)}>
                <td title={a.rule_basis ?? ""}>{RULE_NAMES[a.rule] ?? a.rule}</td>
                <td><b>{a.dev_a}</b> <code>{a.raw_a}</code><div className="muted">{a.file_a} {a.loc_a}</div></td>
                <td><b>{a.dev_b}</b> <code>{a.raw_b}</code><div className="muted">{a.file_b} {a.loc_b}</div></td>
                <td className="mono">{sec(a.measured_ms)}</td>
                <td className="mono">{a.expected_lag_ms ? sec(a.expected_lag_ms) : "none"}</td>
                <td className="mono">{a.used_in_solve ? sec(a.residual_ms) : "not used"}</td>
                <td>{a.used_in_solve ? "yes" : <span className="amber-text" title={a.refused ?? ""}>refused: {a.refused}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <aside className="source-pane">
        {!anchor && (() => {
          const d = devices.find((x) => x.label === dev);
          if (d && !d.method?.startsWith("REFERENCE")) return <ManualOffset key={d.label} device={d} onReviewed={onReviewed} />;
          return <p className="muted pane-empty">Select an anchor pair to see both source rows, or a device to set its offset by hand.</p>;
        })()}
        {anchor && (
          <>
            <header>
              <div><b>Anchor #{anchor.id}</b> <span className="muted">{RULE_NAMES[anchor.rule]}</span></div>
              <button className="link" onClick={() => setAnchor(null)}>close ✕</button>
            </header>
            <p className="muted">
              Measurement σ for this rule: {sec(anchor.rule_sigma_ms)}. {anchor.rule_basis}
              {anchor.expected_lag_ms !== 0 && <><br />Expected delay subtracted before solving:{" "}
                {sec(anchor.expected_lag_ms)} (midpoint of the assumed range; residual = A − B − delay − offsets)</>}
              {anchor.refused && <><br /><span className="amber-text">Refused: {anchor.refused}</span></>}
            </p>
            <h4>A · {anchor.dev_a} clock</h4>
            <SourceExcerpt refId={anchor.ref_a} context={4} compact />
            <h4>B · {anchor.dev_b} clock</h4>
            <SourceExcerpt refId={anchor.ref_b} context={4} compact />
          </>
        )}
      </aside>
    </div>
  );
}
