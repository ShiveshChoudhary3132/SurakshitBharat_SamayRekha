"use client";

import { apiFetch } from "./api";
import { useCallback, useEffect, useState } from "react";
import { apiJson, getReviewer, postJson } from "./review";
import { Device } from "./types";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Entry = { id: number; target_type: string; target_id: number; reviewer: string; action: string;
  reason: string | null; ts: string; prev_hash: string; entry_hash: string };
type Memo = { file: string; ocr: string; seized_at: { raw: string; line: string; locator: string; conf: number;
  iso_assumed_ist: string; note: string } | null;
  imeis: { label: string; imei: string; line: string; locator: string; check_digit_ok: boolean; swap_candidates: string[] }[];
  llm: { used: boolean; model: string | null; problem: string | null;
    fields: Record<string, { value: string | null; status: string; why?: string; discarded?: string }> } };
type Verify = { ok: boolean; entries: number; first_bad_id: number | null; problem: string | null;
  files: { source_id: number; file_name: string; ok: boolean; problem: string | null }[];
  head_id: number | null; head_hash: string | null; checkpoint: string | null };

type Seal = { ledger_entry: number; signed_by: string[]; size: number; root: string; note: string; ts: string;
  problem: string | null; consistent_with_now: boolean; proof_hashes: number };

export default function LedgerPanel({ devices, onChanged }:
  { devices: Device[]; onChanged: (skipped: Record<string, string>) => void }) {
  const [sDev, setSDev] = useState("handset");
  const [sAt, setSAt] = useState("2026-11-08T11:30:00+05:30");
  const [sMsg, setSMsg] = useState<string | null>(null);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [verify, setVerify] = useState<Verify | null>(null);
  const [busy, setBusy] = useState(false);
  const [checkpoint, setCheckpoint] = useState("");
  const [memos, setMemos] = useState<Memo[]>([]);
  const [signer, setSigner] = useState("");
  const [seals, setSeals] = useState<Seal[]>([]);
  const [sealMsg, setSealMsg] = useState<string | null>(null);
  // Each ledger write gets its own in-flight guard so a double click cannot append twice.
  const [sealing, setSealing] = useState(false);
  const [recording, setRecording] = useState(false);
  const [demoBusy, setDemoBusy] = useState(false);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const loadSeals = useCallback(async () => {
    setSeals((await apiJson("/api/ledger/seals")).checkpoints ?? []);
  }, []);
  const load = useCallback(async () => {
    setEntries((await apiJson("/api/ledger")).entries ?? []);
    setLoadErr(null);
  }, []);
  const reload = useCallback(
    () => Promise.all([load(), loadSeals()]).catch((e) => setLoadErr(errText(e))), [load, loadSeals]);
  useEffect(() => { reload(); }, [reload]);
  useEffect(() => {
    apiFetch("/api/seizure-memo").then((r) => r.json()).then((b) => setMemos(b.memos ?? [])).catch(() => setMemos([]));
  }, []);

  async function sealLedger() {
    if (sealing) return;
    setSealMsg(null);
    setSealing(true);
    try {
      const b = await postJson("/api/ledger/seal", { signer });
      setSealMsg(`Sealed ${b.size} entries as ${b.signer} (ledger entry #${b.ledger_entry}).`);
    } catch (e) {
      setSealMsg(`Refused: ${errText(e)}`);
    } finally {
      setSealing(false);
    }
    await reload();
  }

  async function runVerify() {
    setBusy(true);
    try {
      setVerify(await postJson<Verify>("/api/ledger/verify", { checkpoint: checkpoint.trim() || null }));
    } catch (e) {
      setVerify({ ok: false, entries: 0, first_bad_id: null, problem: errText(e), files: [],
        head_id: null, head_hash: null, checkpoint: null });
    } finally { setBusy(false); }
    await reload();
  }
  async function recordSeizure() {
    if (recording) return;
    setSMsg(null);
    setRecording(true);
    try {
      const b = await postJson("/api/custody/seizure", {
        device: sDev, seized_at: sAt, reviewer: getReviewer(), basis: "entered by IO from seizure memo" });
      setSMsg(`Recorded as ledger entry #${b.ledger_entry}; rule bank re-run.`);
      onChanged(b.rules?.skipped ?? {});
    } catch (e) {
      setSMsg(`Rejected: ${errText(e)}`);
      return;
    } finally {
      setRecording(false);
    }
    await reload();
  }
  async function demo(kind: "tamper" | "restore") {
    setDemoBusy(true);
    try {
      await postJson(`/api/ledger/demo-${kind}`, {});
      setVerify(null);
    } catch (e) {
      setLoadErr(`demo ${kind}: ${errText(e)}`);
      return;  // keep the message; a reload would clear it
    } finally {
      setDemoBusy(false);
    }
    await reload();
  }

  return (
    <div className="ledger">
      <div className="ledger-bar">
        <button onClick={runVerify} disabled={busy}>{busy ? "Recomputing…" : "Verify ledger integrity"}</button>
        {verify && (verify.ok
          ? <span className="verdict ok">✔ Chain intact: {verify.entries} entries recomputed, {verify.files.length} evidence files re-hashed and matching</span>
          : <span className="verdict bad">✖ INTEGRITY FAILURE: {verify.problem}{verify.first_bad_id !== null && ` (entry #${verify.first_bad_id})`}</span>)}
        <input className="checkpoint" value={checkpoint} onChange={(e) => setCheckpoint(e.target.value)}
               placeholder="recorded checkpoint N:hash (optional)" size={34} aria-label="Recorded checkpoint (N:hash)"
               title="Entry number and hash written down earlier; catches a ledger that was cut short or rebuilt" />
        <span className="spacer" />
        <span className="muted">demo:</span>
        <button className="ghost" disabled={demoBusy} onClick={() => demo("tamper")}>edit a row in SQLite</button>
        <button className="ghost" disabled={demoBusy} onClick={() => demo("restore")}>restore</button>
      </div>
      {loadErr && <div className="error">Could not load the ledger: {loadErr}</div>}
      {/* The head is offered as a checkpoint to write down only when everything verified: one copied
          from a failing ledger would later vouch for the tampered or rebuilt copy. */}
      {verify && ((verify.ok && verify.head_id !== null) || verify.checkpoint) && (
        <div className="head-note">
          {verify.ok && verify.head_id !== null && <>
            Head: <code>{verify.head_id}:{verify.head_hash?.slice(0, 16)}</code>{" "}
            <span className="muted">Write this in the case diary or custody form. Checking against it later shows
              whether the ledger was cut short or rebuilt, which the chain alone cannot.</span>
          </>}
          {verify.checkpoint && <div className="muted">Checkpoint: {verify.checkpoint}</div>}
        </div>
      )}
      {verify && verify.files.some((f) => !f.ok) && (
        <div className="error">
          Files that no longer match their registered hash:{" "}
          {verify.files.filter((f) => !f.ok).map((f) => `${f.file_name} (source #${f.source_id}: ${f.problem})`).join(" · ")}
        </div>
      )}
      <div className="seal">
        <b>Seal the ledger</b>
        <input value={signer} onChange={(e) => setSigner(e.target.value)} placeholder="your name" size={18}
               aria-label="Signer name" />
        <button onClick={sealLedger} disabled={sealing || !signer.trim()}>Sign checkpoint</button>
        <span className="muted small">
          Signs the ledger&apos;s size and Merkle root with your own Ed25519 key, kept in <code>var/keys/</code>
          (keep it on removable media). A rebuilt or shortened ledger can no longer match a signed checkpoint.
          An integrity seal for the hash report, not an IT Act electronic signature.
        </span>
        {sealMsg && <div className="muted">{sealMsg}</div>}
        {seals.length > 0 && (
          <table className="trace">
            <thead><tr><th>Entry</th><th>Signed by</th><th className="num">Size</th><th>Root</th><th>Now</th></tr></thead>
            <tbody>{seals.map((x) => (
              <tr key={x.ledger_entry} title={x.note}>
                <td>#{x.ledger_entry}</td><td>{x.signed_by.join(", ") || "none"}</td><td className="num">{x.size}</td>
                <td><code>{x.root.slice(0, 16)}…</code></td>
                <td>{x.problem ? <span className="red-text">{x.problem}</span>
                  : x.consistent_with_now ? <span className="muted">today&apos;s ledger extends it ({x.proof_hashes}-hash proof)</span>
                  : <span className="red-text">today&apos;s ledger does not extend it</span>}</td>
              </tr>))}</tbody>
          </table>)}
      </div>
      <div className="seizure">
        <b>Record seizure time</b>
        <select value={sDev} onChange={(e) => setSDev(e.target.value)} aria-label="Seized device">
          {devices.filter((d) => !d.method?.startsWith("REFERENCE")).map((d) =>
            <option key={d.id} value={d.label}>{d.label}</option>)}
        </select>
        <input value={sAt} onChange={(e) => setSAt(e.target.value)} size={28} aria-label="Seizure time (ISO 8601 with offset)"
               title="ISO 8601 with an explicit offset; naive times are refused" />
        <button className="ghost" disabled={recording || !sAt.trim()} onClick={recordSeizure}>record</button>
        {sMsg && <span className="muted">{sMsg}</span>}
      </div>
      {memos.map((m) => (
        <div key={m.file} className="memo-card">
          <div className="memo-head"><b>{m.file}</b> <span className="muted">OCR: {m.ocr}</span></div>
          {m.seized_at ? (
            <div className="memo-row">
              <span className="memo-k">Seizure time</span>
              <span><code>{m.seized_at.raw}</code> <span className="badge tone-amber">no zone on memo · IST assumed</span>{" "}
                <span className="muted">{m.seized_at.locator} · OCR confidence {m.seized_at.conf.toFixed(0)}</span></span>
              <button className="ghost" onClick={() => setSAt(m.seized_at!.iso_assumed_ist)}>use in form</button>
            </div>
          ) : <div className="memo-row muted">No seizure date and time found on the memo.</div>}
          {m.imeis.map((x) => (
            <div key={x.locator} className="memo-row">
              <span className="memo-k">{x.label}</span>
              <span><code>{x.imei}</code>{" "}
                {x.check_digit_ok
                  ? <span className="badge tone-solid">check digit matches</span>
                  : <span className="badge tone-amber">check digit fails · verify against the handset</span>}
                {!x.check_digit_ok && x.swap_candidates.length > 0 &&
                  <span className="muted"> one adjacent swap gives: {x.swap_candidates.join(", ")} (not chosen)</span>}
              </span>
            </div>
          ))}
          <details className="muted memo-llm">
            <summary>Descriptive fields {m.llm.used ? `copied by local model ${m.llm.model}` : `(${m.llm.problem})`}</summary>
            {Object.entries(m.llm.fields).map(([k, f]) => (
              <div key={k}>{k.replace(/_/g, " ")}: {f.value ? <code>{f.value}</code> : <>{f.status}{f.why ? ` (${f.why})` : ""}</>}</div>
            ))}
            <div>A value is kept only if it appears word for word in the OCR text; the model decides nothing.</div>
          </details>
        </div>
      ))}
      <p className="muted">
        entry_hash = SHA-256(prev_hash ‖ entry). Every file is hashed and logged here before any parser reads
        it. The ledger is append-only; re-ingesting adds entries, it never rewrites them.
      </p>
      <table className="grid ledger-table">
        <thead><tr><th>#</th><th>Time (UTC)</th><th>Action</th><th>Target</th><th>Detail</th><th>prev → entry hash</th></tr></thead>
        <tbody>
          {entries.map((e) => (
            <tr key={e.id} className={verify && verify.first_bad_id !== null && e.id >= verify.first_bad_id ? "bad" : ""}>
              <td>{e.id}</td>
              <td className="mono">{e.ts.replace("T", " ").slice(0, 23)}</td>
              <td><b>{e.action}</b></td>
              <td>{e.target_type} {e.target_id || ""}</td>
              <td className="mono detail">{e.reason}</td>
              <td className="mono muted">{e.prev_hash.slice(0, 10)}… → {e.entry_hash.slice(0, 10)}…</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
