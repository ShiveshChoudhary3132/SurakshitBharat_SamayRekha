"use client";

import { activate } from "./a11y";
import { FindingRow } from "./FindingsPanel";
import OffsetChart from "./OffsetChart";
import { STATUS_INFO, STATUS_ORDER, Status, Tab } from "./labels";
import { Device, EventRow } from "./types";

export type IngestFile = { file_name: string; relative_path: string; sha256: string; adapters: string[];
  events: number; duplicate_of_source?: number; errors?: { adapter: string; error: string }[] };

const KIND_NAMES: Record<string, string> = {
  MESSAGE: "Chat messages", CALL: "Calls", SMS: "SMS", DVR_MOTION: "CCTV motion", PHOTO: "Photo capture times",
  FILE_MTIME: "File modified times", TXN: "Bank transactions", SEIZURE: "Seizure memo",
};

type Props = {
  events: EventRow[]; devices: Device[]; findings: FindingRow[]; files: IngestFile[];
  integrity: { changed: string[]; missing: string[]; restored?: string[] } | null;
  busy: boolean; onIngest: () => void; onGo: (t: Tab) => void;
  onUpload: () => void; canLoadDemo: boolean; uploaded: boolean;
  onFindings: (f: { status?: Status; review?: "undecided" }) => void;
};

export default function Overview({ events, devices, findings, files, integrity, busy, onIngest, onGo, onFindings, onUpload, canLoadDemo, uploaded }: Props) {
  if (!events.length) {
    return (
      <div className="page overview">
        <section className="hero">
          <h2>Start with the evidence folder</h2>
          <p>
            Samay-Rekha reads a folder of seized digital evidence (chat exports, call logs, the operator&apos;s
            call records, CCTV logs, photos, bank statements, the seizure memo), records a fingerprint of every
            file in a custody ledger, and puts every timestamped row on one timeline, corrected for each
            device&apos;s clock. The analysis runs on the server this site talks to, with no AI service
            and no outside calls.
          </p>
          {uploaded ? (
            <p>Nothing in the uploaded folder had a timestamp this version can read. Check the files list, or upload another folder.</p>
          ) : null}
          <div className="row-actions">
            {canLoadDemo && !uploaded && (
              <button className="primary" onClick={onIngest} disabled={busy}>
                {busy ? "Reading the folder…" : "Load the demo evidence folder"}
              </button>
            )}
            <button className={canLoadDemo && !uploaded ? "ghost" : "primary"} onClick={onUpload}>Upload your own folder</button>
          </div>
          <p className="muted">The demo case is synthetic: every name, number and account in it is made up.</p>
        </section>
      </div>
    );
  }

  const live = findings.filter((f) => f.review?.state !== "DISMISSED");
  const undecided = findings.filter((f) => !f.review);
  const byStatus = Object.fromEntries(STATUS_ORDER.map((s) => [s, live.filter((f) => f.status === s).length])) as Record<Status, number>;
  const openConflicts = undecided.filter((f) => f.status === "CONFLICT");
  const corrected = devices.filter((d) => d.clock_offset_ms !== null && !d.method?.startsWith("REFERENCE"));
  const unknownClock = devices.filter((d) => d.clock_offset_ms === null);
  const assumed = new Set(events.filter((e) => e.provenance_class === "NAIVE_ASSUMED_IST").map((e) => e.file_name));
  const unreadable = files.filter((f) => f.errors?.length);
  const fileCount = files.length || new Set(events.map((e) => e.source_id)).size;
  const kinds = new Map<string, number>();
  for (const e of events) kinds.set(e.kind, (kinds.get(e.kind) ?? 0) + 1);
  const kindRows = Array.from(kinds).sort((a, b) => b[1] - a[1]);
  const maxKind = Math.max(...kindRows.map((k) => k[1]));
  const first = Math.min(...events.map((e) => e.utc_lower)), last = Math.max(...events.map((e) => e.utc_upper));

  const attention: { tone: string; text: string; action: string; go: () => void }[] = [];
  const drift = findings.filter((f) => f.module === "intake" && !f.review).map((f) => f.basis.path as string);
  if (drift.length)
    attention.push({ tone: "red", text: `Evidence changed since its first registration: ${drift.join(", ")}. Export is held until a reviewer decides.`,
                     action: "Review", go: () => onFindings({ status: "CONFLICT", review: "undecided" }) });
  for (const f of unreadable)
    attention.push({ tone: "red", text: `${f.file_name} could not be read, so none of its rows are in the analysis.`,
                     action: "See ledger", go: () => onGo("ledger") });
  if (openConflicts.length)
    attention.push({ tone: "red", text: `${openConflicts.length} conflict${openConflicts.length > 1 ? "s" : ""} between records, not yet decided by a reviewer.`,
                     action: "Open conflicts", go: () => onFindings({ status: "CONFLICT", review: "undecided" }) });
  if (unknownClock.length)
    attention.push({ tone: "red", text: `Clock offset unknown for ${unknownClock.map((d) => d.label).join(", ")}: too few anchors to measure it. Its times are shown wide, not guessed.`,
                     action: "Clocks", go: () => onGo("clocks") });
  if (assumed.size)
    attention.push({ tone: "amber", text: `${assumed.size} file${assumed.size > 1 ? "s give" : " gives"} times with no time zone. They are read as IST and marked amber to verify.`,
                     action: "Timeline", go: () => onGo("timeline") });
  if (undecided.length - openConflicts.length > 0)
    attention.push({ tone: "amber", text: `${undecided.length - openConflicts.length} other finding${undecided.length - openConflicts.length > 1 ? "s" : ""} waiting for a reviewer's decision.`,
                     action: "Open", go: () => onFindings({ review: "undecided" }) });

  return (
    <div className="page overview">
      <p className="lede">
        <b>{events.length} events</b> from <b>{fileCount} {files.length ? "evidence files" : "files that gave events"}</b>, between{" "}
        {istDay(first)} and {istDay(last)}, on {devices.length} device clocks.
      </p>

      <div className="ov-grid">
        <section className="sec">
          <h3>Needs attention</h3>
          {attention.length === 0 && <p className="muted">Nothing is waiting on a reviewer.</p>}
          <ul className="attention">
            {attention.map((a, i) => (
              <li key={i} className={`tone-${a.tone}`}>
                <span>{a.text}</span>
                <button className="link" onClick={a.go}>{a.action}</button>
              </li>
            ))}
          </ul>
        </section>

        <section className="sec">
          <h3>Findings</h3>
          <table className="plain-table">
            <thead><tr><th>Label</th><th className="num">Open</th><th className="num">Undecided</th></tr></thead>
            <tbody>
              {STATUS_ORDER.map((st) => (
                <tr key={st} className="clickable" {...activate(() => onFindings({ status: st }), undefined)}>
                  <td><span className={`dotlabel tone-${STATUS_INFO[st].tone}`}>{STATUS_INFO[st].label}</span></td>
                  <td className="num">{byStatus[st]}</td>
                  <td className="num">{undecided.filter((f) => f.status === st).length}</td>
                </tr>
              ))}
              <tr className="total"><td>Dismissed</td><td className="num">{findings.length - live.length}</td><td /></tr>
            </tbody>
          </table>
        </section>

        <section className="sec">
          <h3>Device clocks <button className="link small" onClick={() => onGo("clocks")}>Details</button></h3>
          <OffsetChart devices={devices} />
        </section>

        <section className="sec">
          <h3>Records by type</h3>
          <table className="bars">
            <tbody>
              {kindRows.map(([k, n]) => (
                <tr key={k}>
                  <td>{KIND_NAMES[k] ?? k.toLowerCase().replace(/_/g, " ")}</td>
                  <td className="barcell"><span style={{ width: `${(n / maxKind) * 100}%` }} /></td>
                  <td className="num">{n}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>

      {files.length > 0 && (
        <section className="sec">
          <details>
            <summary><h3>Evidence files ({files.length})</h3></summary>
            <table className="grid plain">
              <thead><tr><th>File</th><th>Read as</th><th className="num">Events</th><th>SHA-256</th></tr></thead>
              <tbody>
                {files.map((f) => (
                  <tr key={f.relative_path} className={f.errors?.length ? "badrow" : ""}>
                    <td>{f.relative_path}</td>
                    <td className="muted">
                      {f.errors?.length ? "could not be read"
                        : f.duplicate_of_source ? `identical copy of source #${f.duplicate_of_source}`
                        : f.adapters.join(", ") || "fingerprinted only"}
                    </td>
                    <td className="num">{f.events || 0}</td>
                    <td><code title={f.sha256}>{f.sha256.slice(0, 12)}…</code></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </section>
      )}
    </div>
  );
}

function istDay(ms: number) {
  return new Date(ms + 5.5 * 3600_000).toISOString().slice(0, 16).replace("T", " ") + " IST";
}
