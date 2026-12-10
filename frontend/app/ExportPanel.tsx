"use client";

import { apiUrl } from "./api";
import { useCallback, useEffect, useState } from "react";
import { activate } from "./a11y";
import { apiJson, getReviewer, postJson, setReviewer } from "./review";

type Result = { result: "PASS" | "FAIL" | "CANNOT-DETERMINE"; basis: string };
type Exhibit = { source_id: number; file: string; sha256: string; size_bytes: number; devices: string[];
  results: Record<string, Result> };
type Checklist = { act: string; disclaimer: string; items: { id: string; clause: string; label: string }[];
  exhibits: Exhibit[]; totals: Record<string, number>;
  ledger: { ok: boolean; entries: number; problem: string | null } };
type Built = { name: string; bytes: number; sha256: string; ledger_entry: { id: number; entry_hash: string };
  manifest: { files: Record<string, { sha256: string; bytes: number }> } };

const SHORT: Record<string, string> = {
  "S63-HASH": "Hash", "S63-CUSTODY": "Custody", "S63-DEVICE": "Device", "S63-MANNER": "Manner",
  "S63-REGULAR-USE": "Use", "S63-CLOCK": "Clock", "S63-INTEGRITY": "Integrity", "S63-SIGNATORY": "Signed",
};
const TONE: Record<string, string> = { PASS: "solid", FAIL: "red", "CANNOT-DETERMINE": "amber" };
const LABEL: Record<string, string> = { PASS: "PASS", FAIL: "FAIL", "CANNOT-DETERMINE": "C-D" };

/** Section 63 checklist and the export bundle. Draft for a signatory; it decides nothing. */
export default function ExportPanel({ caseId }: { caseId: string }) {
  const [cl, setCl] = useState<Checklist | null>(null);
  const [sel, setSel] = useState<{ ex: Exhibit; item: string } | null>(null);
  const [reviewer, setRev] = useState(getReviewer());
  const [busy, setBusy] = useState(false);
  const [built, setBuilt] = useState<Built | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const [loadErr, setLoadErr] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setCl(await apiJson<Checklist>(`/api/section63?case_id=${encodeURIComponent(caseId)}`));
      setLoadErr(null);
    } catch (e) {
      setLoadErr(e instanceof Error ? e.message : String(e));
    }
  }, [caseId]);
  useEffect(() => { load(); }, [load]);

  async function build() {
    setBusy(true);
    setErr(null);
    setBuilt(null);
    try {
      setReviewer(reviewer);
      setBuilt(await postJson<Built>(`/api/export?case_id=${encodeURIComponent(caseId)}`, { reviewer }));
      await load();
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  }

  if (!cl) return (
    <div className="ledger">
      {loadErr ? <div className="error">Could not evaluate the checklist: {loadErr}</div>
        : <p className="muted">Evaluating the checklist…</p>}
    </div>);
  const item = sel && cl.items.find((i) => i.id === sel.item);
  const res = sel && sel.ex.results[sel.item];
  return (
    <div className="ledger export">
      <div className="draft-notice">
        <b>Draft for a qualified signatory, not a legal opinion.</b> This checklist and the certificate do not
        decide admissibility. PASS means only that this tool could show the item from the evidence folder and the
        custody ledger; CANNOT-DETERMINE means a person must establish it. Clause references are the tool&apos;s
        mapping to {cl.act}; check them against the official text.
      </div>

      <div className="ledger-bar">
        {(["PASS", "FAIL", "CANNOT-DETERMINE"] as const).map((k) => (
          <span key={k} className={`badge tone-${TONE[k]}`}>{k}: {cl.totals[k] ?? 0}</span>
        ))}
        <span className="muted">
          Ledger: {cl.ledger.ok ? `chain of ${cl.ledger.entries} entries verifies` : `does not verify: ${cl.ledger.problem}`}
        </span>
      </div>

      <table className="checks s63">
        <thead>
          <tr><th>Exhibit</th>{cl.items.map((i) => <th key={i.id} title={`${i.label} (${i.clause})`}>{SHORT[i.id] ?? i.id}</th>)}</tr>
        </thead>
        <tbody>
          {cl.exhibits.map((ex) => (
            <tr key={ex.source_id}>
              <td>{ex.file}</td>
              {cl.items.map((i) => {
                const r = ex.results[i.id];
                const on = sel?.ex.source_id === ex.source_id && sel.item === i.id;
                return (
                  <td key={i.id} className={`cell tone-${TONE[r.result]}${on ? " on" : ""}`}
                      {...activate(() => setSel({ ex, item: i.id }))} aria-current={on ? "true" : undefined}
                      aria-label={`${ex.file}, ${i.label}: ${r.result}`} title={r.basis}>{LABEL[r.result]}</td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {sel && item && res && (
        <div className="s63-basis">
          <div><b>{sel.ex.file}</b> · {item.id} · <span className="muted">{item.clause}</span></div>
          <div>{item.label}: <span className={`badge tone-${TONE[res.result]}`}>{res.result}</span></div>
          <div>{res.basis}</div>
        </div>
      )}
      {!sel && <p className="muted">Click a cell for the clause and the basis of the result. C-D = CANNOT-DETERMINE.</p>}

      <h3>Export bundle</h3>
      <p className="muted">
        One zip: reviewed timeline PDF, Section 63 draft PDF (checklist, Part A / Part B certificates with hash
        values filled and every unverifiable field left blank, hash report), the checklist as JSON, the custody
        ledger, and <code>verify_ledger.py</code>. The ledger records the hash of each document as an
        EXPORT_CREATED entry. Run <code>python verify_ledger.py</code> inside the unzipped folder: it prints a
        green VERIFIED, or a red line naming the first entry or file that changed. Export is refused while the
        ledger or any evidence file fails verification.
      </p>
      <p className="muted">
        The ledger entry also records a Merkle root over every exhibit&apos;s hash, and the bundle carries each
        exhibit&apos;s audit path. <code>python verify_ledger.py --exhibit path/to/IMG_0401.jpg</code> shows that one
        copy is among the certified exhibits without needing any of the others.
      </p>
      <div className="review-buttons">
        <label className="muted">Reviewer{" "}
          <input className="reviewer" value={reviewer} onChange={(e) => setRev(e.target.value)} />
        </label>
        <button disabled={busy || !reviewer.trim()} onClick={build}>
          {busy ? "Building…" : "Build export bundle"}</button>
      </div>
      {err && <div className="error">Export refused: {err}</div>}
      {built && (
        <div className="s63-built">
          <div>
            <a href={apiUrl(`/api/export/${encodeURIComponent(built.name)}`)} download>{built.name}</a>{" "}
            <span className="muted">({(built.bytes / 1024).toFixed(0)} KB) · recorded as ledger entry
              #{built.ledger_entry.id}</span>
          </div>
          <table className="checks">
            <thead><tr><th>File</th><th>Bytes</th><th>SHA-256</th></tr></thead>
            <tbody>
              {Object.entries(built.manifest.files).map(([n, m]) => (
                <tr key={n}><td>{n}</td><td>{m.bytes}</td><td><code>{m.sha256}</code></td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
