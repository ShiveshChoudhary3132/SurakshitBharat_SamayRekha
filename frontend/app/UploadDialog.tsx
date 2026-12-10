"use client";

import { useEffect, useRef, useState } from "react";
import { API_BASE } from "./api";
import { apiError } from "./review";

type Limits = { max_mb: number; max_files: number; ttl_hours: number | null };
type Picked = { file: File; rel: string };

const fmtMb = (b: number) => (b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} KB` : `${(b / 1024 / 1024).toFixed(1)} MB`);

/** Relative paths inside the chosen folder, without the folder's own name in front. */
function relPaths(files: File[]): Picked[] {
  const rels = files.map((f) => ((f as any).webkitRelativePath as string) || f.name);
  const tops = new Set(rels.map((r) => (r.includes("/") ? r.split("/")[0] : "")));
  const strip = tops.size === 1 && !tops.has("");
  return files.map((file, i) => ({ file, rel: strip ? rels[i].split("/").slice(1).join("/") : rels[i] }));
}

export default function UploadDialog({ limits, onClose, onDone }:
  { limits: Limits | null; onClose: () => void; onDone: (caseId: string, report: any) => void }) {
  const [picked, setPicked] = useState<Picked[]>([]);
  const [folder, setFolder] = useState("");
  const [phase, setPhase] = useState<"pick" | "sending" | "reading">("pick");
  const [sent, setSent] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const cancelled = useRef(false);
  const dirInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    // webkitdirectory is not in React's input typings; set it on the element
    dirInput.current?.setAttribute("webkitdirectory", "");
    const k = (e: KeyboardEvent) => { if (e.key === "Escape" && phase === "pick") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose, phase]);

  const total = picked.reduce((n, p) => n + p.file.size, 0);
  const tooBig = limits ? total > limits.max_mb * 1024 * 1024 : false;
  const tooMany = limits ? picked.length > limits.max_files : false;

  function choose(list: FileList | null) {
    const files = Array.from(list ?? []);
    setErr(null);
    setPicked(relPaths(files));
    const first = (files[0] as any)?.webkitRelativePath as string | undefined;
    setFolder(first?.includes("/") ? first.split("/")[0] : "");
  }

  async function call(path: string, init: RequestInit = {}) {
    const r = await fetch(API_BASE + path, init);
    const body = await r.json().catch(() => null);
    if (!r.ok) throw new Error(apiError(body, `${r.status} ${r.statusText}`));
    return body;
  }

  async function start() {
    cancelled.current = false;
    setErr(null); setPhase("sending"); setSent(0);
    let cid: string | null = null;
    try {
      cid = (await call("/api/uploads", { method: "POST" })).case_id as string;
      let done = 0;
      const queue = [...picked];
      // three at a time: quicker than one by one, without flooding a small server
      await Promise.all([0, 1, 2].map(async () => {
        for (let p = queue.shift(); p; p = queue.shift()) {
          if (cancelled.current) throw new Error("cancelled");
          await call(`/api/uploads/${cid}/files?path=${encodeURIComponent(p.rel)}`,
                     { method: "PUT", body: p.file, headers: { "Content-Type": "application/octet-stream" } });
          done += p.file.size;
          setSent(done);
        }
      }));
      setPhase("reading");
      const report = await call(`/api/uploads/${cid}/ingest`, { method: "POST" });
      onDone(cid, report);
    } catch (e) {
      if (cid) fetch(`${API_BASE}/api/uploads/${cid}`, { method: "DELETE" }).catch(() => {});
      setErr(cancelled.current ? null : String((e as Error).message ?? e));
      setPhase("pick");
    }
  }

  return (
    <div className="overlay" onClick={phase === "pick" ? onClose : undefined}>
      <div className="sheet upload" role="dialog" aria-modal="true" aria-label="Upload an evidence folder"
           onClick={(e) => e.stopPropagation()}>
        <header>
          <h2>Upload an evidence folder</h2>
          {phase === "pick" && <button className="link" onClick={onClose}>close ✕</button>}
        </header>

        <div className="pickers">
          <label className="pick">
            <input ref={dirInput} type="file" multiple disabled={phase !== "pick"} onChange={(e) => choose(e.target.files)} />
            <span>Choose folder</span>
          </label>
          <label className="pick secondary">
            <input type="file" multiple disabled={phase !== "pick"} onChange={(e) => choose(e.target.files)} />
            <span>or choose files</span>
          </label>
        </div>

        {picked.length > 0 && (
          <table className="plain-table upload-list">
            <thead><tr><th>{folder || "Selected files"}</th><th className="num">Size</th></tr></thead>
            <tbody>
              {picked.slice(0, 8).map((p) => <tr key={p.rel}><td>{p.rel}</td><td className="num">{fmtMb(p.file.size)}</td></tr>)}
              {picked.length > 8 && <tr className="total"><td>and {picked.length - 8} more</td><td /></tr>}
              <tr className="total"><td>{picked.length} files</td><td className="num">{fmtMb(total)}</td></tr>
            </tbody>
          </table>
        )}
        {limits && (
          <p className={tooBig || tooMany ? "red-text small" : "muted small"}>
            Up to {limits.max_files} files and {limits.max_mb} MB.
            {limits.ttl_hours ? ` Uploads are deleted after ${limits.ttl_hours} hours.` : ""}
          </p>
        )}
        <p className="muted small">
          Files are sent to the analysis server and stored there unchanged. On a hosted copy of this site, use
          test or synthetic data only, never real seized evidence.
        </p>

        {phase === "sending" && (
          <div className="progress" aria-label="Upload progress">
            <span style={{ width: `${total ? (sent / total) * 100 : 0}%` }} />
            <em>{fmtMb(sent)} of {fmtMb(total)}</em>
          </div>
        )}
        {phase === "reading" && <p className="small">Hashing and reading the files…</p>}
        {err && <div className="error">{err}</div>}

        <div className="actions">
          {phase === "sending" && <button className="ghost" onClick={() => { cancelled.current = true; }}>Cancel</button>}
          <button className="primary" disabled={!picked.length || tooBig || tooMany || phase !== "pick"} onClick={start}>
            {phase === "pick" ? "Upload and analyse" : phase === "sending" ? "Uploading…" : "Analysing…"}
          </button>
        </div>
      </div>
    </div>
  );
}
