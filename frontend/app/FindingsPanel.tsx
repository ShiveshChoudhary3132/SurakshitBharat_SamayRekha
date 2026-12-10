"use client";

import { useEffect, useMemo, useState } from "react";
import SourceExcerpt from "./SourceExcerpt";
import { activate } from "./a11y";
import { STATUS_INFO, STATUS_ORDER, Status, statusLabel } from "./labels";
import { MIN_REASON, ReviewState, getReviewer, postReview, setReviewer } from "./review";

export type FindingRow = {
  id: number;
  /** Stable across re-runs; `id` is reissued each time the analysis runs again. */
  fingerprint: string;
  rule_id: string;
  module: string;
  severity: string | null;
  title: string;
  detail: string | null;
  confidence: number | null;
  status: "HIGH" | "REVIEW" | "INSUFFICIENT_DATA" | "CONFLICT";
  basis: Record<string, any>;
  strength?: { scale: string | null; words: string };
  review: ReviewState | null;
  source_refs: { source_ref_id: number; locator: string; file_name: string }[];
  event_ids: number[];
};

export const STATUS_TONE: Record<string, string> = {
  CONFLICT: "red",
  REVIEW: "amber",
  INSUFFICIENT_DATA: "grey",
  HIGH: "solid",
};

const MODULE_NAMES: Record<string, string> = {
  intake: "Evidence intake (file changed or missing)",
  rules: "Conflict rule bank",
  clock: "Clock-skew solver",
  pramaan: "Pramaan-Check (file integrity)",
  dhanjaal: "Dhan-Jaal (money trail)",
  seizure: "Seizure memo (scanned, read by OCR)",
  patterns: "Patterns (routines, breaks, repeats, network, wording)",
};

const MODULE_NOTES: Record<string, string> = {
  patterns:
    "Leads, not conclusions. Each one counts records against fixed thresholds in " +
    "patterns/thresholds.yaml (scam wording: patterns/phrases.yaml) and cites every row it counted. " +
    "Times are corrected times; records whose time is still uncertain by more than 20 minutes are " +
    "left out of the time-of-day rules. One person seen under several names or numbers is joined only " +
    "where the evidence ties them (a matched call, a bank SMS matched to its statement row, the same printed name).",
  intake:
    "Each load compares every evidence file with the hash the custody ledger recorded the first time " +
    "that path was registered for this case. A changed or missing file is a CONFLICT, and the Section 63 " +
    "export is held until a reviewer accepts or dismisses it with a reason.",
  pramaan:
    "Structural checks only: quantisation tables, segment markers, EXIF dates, dimensions, PDF " +
    "revisions and signature byte ranges. It does not detect AI-generated or AI-manipulated media, " +
    "and PDF signatures are not cryptographically validated. A Consistent verdict is not proof " +
    "that the content is true.",
};

const OUTCOME_TONE: Record<string, string> = { flag: "red", info: "amber", pass: "solid", na: "grey" };

function FindingReview({ f, onChanged }: { f: FindingRow; onChanged: () => void }) {
  const [mode, setMode] = useState(false);
  const [reviewer, setRev] = useState(getReviewer());
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function act(action: string, why?: string) {
    setBusy(true); setErr(null);
    try {
      setReviewer(reviewer);
      await postReview("finding", { finding_id: f.id, action, reviewer, reason: why ?? null });
      setMode(false); setReason(""); onChanged();
    } catch (e) { setErr(String((e as Error).message ?? e)); } finally { setBusy(false); }
  }
  const short = reason.trim().length < MIN_REASON;
  return (
    <div className="review-box">
      {f.review && (
        <div className={`review-state ${f.review.state.toLowerCase()}`}>
          <b>{f.review.state === "DISMISSED" ? "DISMISSED as false alarm" : "ACCEPTED"}</b> by {f.review.reviewer}
          {" "}· ledger #{f.review.ledger_id}{f.review.reason && <> · “{f.review.reason}”</>}
          <button className="link" disabled={busy} onClick={() => act("REOPEN")}>reopen</button>
        </div>
      )}
      <div className="review-buttons">
        <label className="muted">Reviewer{" "}
          <input className="reviewer" value={reviewer} onChange={(e) => setRev(e.target.value)} /></label>
        <button disabled={busy || f.review?.state === "ACCEPTED"} onClick={() => act("ACCEPT")}>Accept</button>
        <button disabled={busy || f.review?.state === "DISMISSED"} onClick={() => setMode(!mode)}>
          Dismiss as false alarm</button>
      </div>
      {mode && (
        <div className="review-form">
          <textarea rows={2} placeholder="Why is this a false alarm? Written to the custody ledger (required)"
                    value={reason} onChange={(e) => setReason(e.target.value)} />
          <button disabled={busy || short} onClick={() => act("DISMISS", reason)}>Dismiss</button>
          {short && <span className="muted"> at least {MIN_REASON} characters</span>}
        </div>
      )}
      {err && <div className="error">{err}</div>}
    </div>
  );
}

export type FindingFilter = {
  statuses: Status[]; review: "all" | "undecided" | "accepted" | "dismissed"; module: string; q: string;
};
export const NO_FILTER: FindingFilter = { statuses: [], review: "all", module: "", q: "" };

const reviewOf = (f: FindingRow) =>
  !f.review ? "undecided" : f.review.state === "DISMISSED" ? "dismissed" : "accepted";

export default function FindingsPanel({ findings, skipped, onShowEvent, focusId, onChanged, filter, setFilter }:
  { findings: FindingRow[]; skipped: Record<string, string>; onShowEvent: (id: number) => void;
    focusId?: string | null; onChanged: () => void;
    filter: FindingFilter; setFilter: (f: FindingFilter) => void }) {
  // Selection is held by fingerprint: a re-load or re-run reissues ids, and an id kept from before
  // could then name a different finding (whose Accept / Dismiss buttons would be the ones shown).
  const [selKey, setSelKey] = useState<string | null>(null);
  const [folded, setFolded] = useState<Set<string>>(new Set());
  const sel = findings.find((f) => f.fingerprint === selKey) ?? null;
  const setSel = (f: FindingRow | null) => setSelKey(f ? f.fingerprint : null);
  // Only when the focus request changes: reloading findings after a review must not pull the
  // selection back to the finding the user arrived from.
  useEffect(() => {
    if (focusId) setSelKey(focusId);
  }, [focusId]);

  const needle = filter.q.trim().toLowerCase();
  const shown = useMemo(() => findings.filter((f) =>
    (!filter.statuses.length || filter.statuses.includes(f.status as Status))
    && (filter.review === "all" || reviewOf(f) === filter.review)
    && (!filter.module || f.module === filter.module)
    && (!needle || [f.title, f.rule_id, f.detail ?? "", ...f.source_refs.map((r) => r.file_name)]
      .join(" ").toLowerCase().includes(needle))), [findings, filter, needle]);
  const groups = useMemo(() => {
    const g = new Map<string, FindingRow[]>();
    for (const f of shown) {
      if (!g.has(f.module)) g.set(f.module, []);
      g.get(f.module)!.push(f);
    }
    return Array.from(g);
  }, [shown]);
  const flat = groups.flatMap(([, fs]) => fs);
  const modules = useMemo(() => Array.from(new Set(findings.map((f) => f.module))), [findings]);
  const count = (pred: (f: FindingRow) => boolean) => findings.filter(pred).length;
  const toggleStatus = (s: Status) => setFilter({ ...filter,
    statuses: filter.statuses.includes(s) ? filter.statuses.filter((x) => x !== s) : [...filter.statuses, s] });
  const onlyStatus = (s: Status) => setFilter({ ...filter, statuses: filter.statuses.length === 1 && filter.statuses[0] === s ? [] : [s] });
  const filtered = filter.statuses.length > 0 || filter.review !== "all" || !!filter.module || !!needle;
  const at = sel ? flat.findIndex((f) => f.id === sel.id) : -1;
  const step = (d: number) => { if (flat.length) setSel(flat[(at + d + flat.length) % flat.length]); };

  // Arrow keys / j k move through the visible list when focus is not in a text field.
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t?.closest?.("input:not([type=checkbox]):not([type=radio]), textarea, select") || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); step(1); }
      if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); step(-1); }
      if (e.key === "Escape") setSel(null);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  });
  useEffect(() => {
    if (sel) document.getElementById(`finding-${sel.id}`)?.scrollIntoView({ block: "nearest" });
  }, [sel?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="clock-layout">
      <section className="clock-left">
        <div className="filterbar">
          <div className="chips" role="group" aria-label="Filter by label">
            {STATUS_ORDER.map((s) => {
              const on = filter.statuses.includes(s);
              return (
                <button key={s} className={`chip tone-${STATUS_INFO[s].tone}${on ? " on" : ""}`} aria-pressed={on}
                        title={`${STATUS_INFO[s].means} Click to show only these; Ctrl+click to add to the selection.`}
                        onClick={(e) => (e.ctrlKey || e.metaKey ? toggleStatus(s) : onlyStatus(s))}>
                  {STATUS_INFO[s].label} <span className="n">{count((f) => f.status === s)}</span>
                </button>
              );
            })}
          </div>
          <div className="seg-ctl" role="group" aria-label="Filter by review decision">
            {(["all", "undecided", "accepted", "dismissed"] as const).map((r) => (
              <button key={r} className={filter.review === r ? "on" : ""} aria-pressed={filter.review === r}
                      onClick={() => setFilter({ ...filter, review: r })}>
                {r === "all" ? "All" : r[0].toUpperCase() + r.slice(1)}
                {r !== "all" && <span className="n">{count((f) => reviewOf(f) === r)}</span>}
              </button>
            ))}
          </div>
          <div className="filter-row">
            <input className="search" placeholder="Search titles, rules, files…" value={filter.q}
                   onChange={(e) => setFilter({ ...filter, q: e.target.value })} />
            <select value={filter.module} onChange={(e) => setFilter({ ...filter, module: e.target.value })}
                    aria-label="Filter by check">
              <option value="">All checks</option>
              {modules.map((m) => <option key={m} value={m}>{MODULE_NAMES[m] ?? m}</option>)}
            </select>
          </div>
          <div className="muted small">
            Showing {shown.length} of {findings.length}
            {filtered && <button className="link" onClick={() => setFilter(NO_FILTER)}>clear filters</button>}
          </div>
        </div>
        {findings.length === 0 && <p className="muted">No findings yet. Load the evidence folder first.</p>}
        {findings.length > 0 && shown.length === 0 && (
          <p className="empty-note">Nothing matches these filters. <button className="link" onClick={() => setFilter(NO_FILTER)}>Clear filters</button></p>)}
        {groups.map(([mod, fs]) => {
          const isFolded = folded.has(mod);
          return (
            <div key={mod} className="fgroup">
              <h3>
                <button className="fold" aria-expanded={!isFolded} onClick={() => {
                  const n = new Set(folded); if (isFolded) n.delete(mod); else n.add(mod); setFolded(n);
                }}>
                  <span className="caret" aria-hidden>{isFolded ? "▸" : "▾"}</span>
                  {MODULE_NAMES[mod] ?? mod} <span className="muted">({fs.length})</span>
                </button>
              </h3>
              {!isFolded && MODULE_NOTES[mod] && <p className="muted module-note">{MODULE_NOTES[mod]}</p>}
              {!isFolded && fs.map((f) => (
                <div key={f.id} id={`finding-${f.id}`} className={(sel?.id === f.id ? "finding sel" : "finding")
                  + ` edge-${STATUS_TONE[f.status]}` + (f.review?.state === "DISMISSED" ? " dismissed" : "")}
                  {...activate(() => setSel(f))} aria-current={sel?.id === f.id ? "true" : undefined}>
                  <div className="fhead">
                    <button className={`badge tone-${STATUS_TONE[f.status]} as-filter`} title={`Show only “${statusLabel(f.status)}”`}
                            onClick={(e) => { e.stopPropagation(); onlyStatus(f.status as Status); }}>
                      {statusLabel(f.status)}
                    </button>
                    {f.review && <span className={`rstate ${f.review.state.toLowerCase()}`}>{f.review.state === "DISMISSED" ? "dismissed" : "accepted"}</span>}
                    {f.basis.verdict && <span className="verdict">{f.basis.verdict}</span>}
                    <code className="rule">{f.rule_id}</code>
                  </div>
                  <div className="ftitle">{f.title}</div>
                  <div className="muted cites">
                    {f.source_refs.length} source row{f.source_refs.length === 1 ? "" : "s"}:{" "}
                    {Array.from(new Set(f.source_refs.map((r) => r.file_name))).join(", ")}
                  </div>
                </div>
              ))}
            </div>
          );
        })}
        {Object.keys(skipped).length > 0 && (
          <div className="fgroup">
            <h3>Rules that could not run <span className="muted">(not findings)</span></h3>
            {Object.entries(skipped).map(([id, why]) => (
              <div key={id} className="muted"><code>{id}</code>: {why}</div>
            ))}
          </div>
        )}
      </section>

      <aside className="source-pane">
        {!sel && (
          <p className="muted pane-empty">Select a finding to see its reasoning and source rows.</p>
        )}
        {sel && (
          <>
            <header>
              <div>
                <span className={`badge tone-${STATUS_TONE[sel.status]}`}>{statusLabel(sel.status)}</span>
                <code>{sel.rule_id}</code>
              </div>
              <div className="pager">
                {at >= 0 && <span className="muted small">{at + 1} / {flat.length}</span>}
                <button className="link" onClick={() => step(-1)} title="Previous (↑ or k)">Previous</button>
                <button className="link" onClick={() => step(1)} title="Next (↓ or j)">Next</button>
                <button className="link" onClick={() => setSel(null)} title="Close (Esc)">✕</button>
              </div>
            </header>
            <h4 className="dtitle">{sel.title}</h4>
            <p className="fdetail">{sel.detail}</p>
            {sel.strength && (
              <p className="muted small" title="Vocabulary of Casey's certainty scale (C0 to C6), capped at C4 for automated checks. A lead, not an evaluative opinion.">
                Strength: {sel.strength.scale && <b>{sel.strength.scale}</b>} {sel.strength.words}
                {sel.confidence !== null && <> · confidence {sel.confidence}</>}
              </p>)}
            <FindingReview key={sel.fingerprint} f={sel} onChanged={onChanged} />
            {sel.basis.checks && (
              <>
                <p className="muted">
                  Verdict <b>{sel.basis.verdict}</b> · {sel.basis.file} · sha256 <code>{String(sel.basis.sha256).slice(0, 16)}…</code>
                  {" "}· analyser {sel.basis.analyser_version}
                </p>
                <table className="checks">
                  <thead><tr><th>Check</th><th>Result</th><th>Detail</th></tr></thead>
                  <tbody>
                    {sel.basis.checks.map((c: any) => (
                      <tr key={c.id}>
                        <td><code>{c.id}</code> {c.label}</td>
                        <td><span className={`badge tone-${OUTCOME_TONE[c.outcome]}`}>{c.outcome}</span></td>
                        <td>{c.detail}{c.locator && <span className="muted"> ({c.locator})</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="muted module-note">{MODULE_NOTES.pramaan}</p>
              </>
            )}
            {!sel.basis.checks && <p className="muted">
              {sel.basis.rule_file
                ? <>Rule file <code>rules/{sel.basis.rule_file}</code> · check <code>{sel.basis.check ?? "none"}</code></>
                : <>Module <code>{sel.module}</code>{sel.basis.check && <> · check <code>{sel.basis.check}</code></>}</>}
              {sel.severity && <> · severity {sel.severity}</>}
            </p>}
            {sel.event_ids.length > 0 && (
              <div className="review-buttons">
                {sel.event_ids.slice(0, 6).map((id) => (
                  <button key={id} className="ghost" onClick={() => onShowEvent(id)}>show event #{id} on the timeline</button>
                ))}
              </div>
            )}
            {sel.source_refs.map((r) => (
              <div key={r.source_ref_id}>
                <h4>{r.file_name} · {r.locator}</h4>
                <SourceExcerpt refId={r.source_ref_id} context={3} compact />
              </div>
            ))}
          </>
        )}
      </aside>
    </div>
  );
}
