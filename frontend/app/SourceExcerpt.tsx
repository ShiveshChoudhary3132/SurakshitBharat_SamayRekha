"use client";

import { apiFetch, apiUrl } from "./api";
import { useEffect, useRef, useState } from "react";
import { apiError } from "./review";
import { SourceView } from "./types";

/** Fetches a SourceRef and renders the exact place in the exhibit, highlighted. */
export default function SourceExcerpt({ refId, context = 40, compact = false }:
  { refId: number; context?: number; compact?: boolean }) {
  const [src, setSrc] = useState<SourceView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const hl = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // A slower response for a previous refId must never be shown under the current one.
    const ctl = new AbortController();
    setSrc(null);
    setErr(null);
    apiFetch(`/api/source-refs/${refId}?context=${context}`, { signal: ctl.signal })
      .then(async (r) => {
        if (r.ok) return r.json();
        const body = await r.json().catch(() => null);
        throw new Error(apiError(body, `${r.status} ${r.statusText}`));
      })
      .then((s) => { if (!ctl.signal.aborted) setSrc(s); })
      .catch((e) => { if (!ctl.signal.aborted) setErr(e instanceof Error ? e.message : String(e)); });
    return () => ctl.abort();
  }, [refId, context]);

  useEffect(() => {
    if (box.current && hl.current) {
      box.current.scrollTop = hl.current.offsetTop - box.current.clientHeight / 2;
    }
  }, [src]);

  return (
    <div className={compact ? "excerpt compact" : "excerpt"}>
      {src && (
        <div className="source-meta">
          <div><b>{src.file_name}</b> · <code>{src.locator}</code></div>
          <div className="muted mono">sha256 {src.sha256}</div>
          <div className="muted">extractor {src.extractor} v{src.extractor_version}</div>
          {src.ocr && (
            <div className="ocr-strip">
              <div className="muted">Scanned line (what the OCR read, below, came from this image;
                OCR confidence {src.ocr.conf.toFixed(0)}):</div>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={apiUrl(src.ocr.image)} alt={`scanned line ${src.locator}`} />
            </div>
          )}
        </div>
      )}
      <div className="source-view" ref={box}>
        {err && <div className="error">Could not load source: {err}</div>}
        {!src && !err && <div className="muted">loading source…</div>}
        {src?.view === "text" &&
          src.lines.map((l) => {
            const on = l.n >= src.highlight[0] && l.n <= src.highlight[1];
            return (
              <div key={l.n} ref={on && l.n === src.highlight[0] ? hl : undefined}
                   className={on ? "line hl" : "line"}>
                <span className="ln">{l.n}</span>
                <span className="tx">{l.text || " "}</span>
              </div>
            );
          })}
        {src?.view === "hex" && (
          <>
            <div className="hexnote">
              bytes {src.highlight[0]}–{src.highlight[1]} of {src.total_bytes}: <code>{src.value}</code>
            </div>
            {src.rows.map((r) => {
              const on = r.n + 15 >= src.highlight[0] && r.n <= src.highlight[1];
              return (
                <div key={r.n} ref={on && r.n <= src.highlight[0] ? hl : undefined}
                     className={on ? "line hl" : "line"}>
                  <span className="ln hexoff">{r.n.toString(16).padStart(8, "0")}</span>
                  <span className="tx">{r.hex.padEnd(47, " ")}  {r.ascii}</span>
                </div>
              );
            })}
          </>
        )}
      </div>
    </div>
  );
}
