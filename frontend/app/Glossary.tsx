"use client";

import { useCallback, useEffect, useState } from "react";
import { GLOSSARY, STATUS_INFO, STATUS_ORDER } from "./labels";

export default function Glossary({ onClose: close }: { onClose: () => void }) {
  const [q, setQ] = useState("");
  // On close, focus goes back to what opened the glossary (its button, or where "?" was pressed).
  // Read during the first render: by the time effects run, autoFocus has already moved focus.
  const [opener] = useState(() => (typeof document === "undefined" ? null : document.activeElement as HTMLElement | null));
  const onClose = useCallback(() => { close(); opener?.focus?.(); }, [close, opener]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  const needle = q.trim().toLowerCase();
  const terms = GLOSSARY.filter((g) => !needle || (g.term + " " + g.text).toLowerCase().includes(needle));
  return (
    <div className="overlay" onClick={onClose}>
      <div className="sheet" role="dialog" aria-modal="true" aria-label="Glossary" onClick={(e) => e.stopPropagation()}>
        <header>
          <h2>Words used in this tool</h2>
          <button className="link" onClick={onClose}>close ✕</button>
        </header>
        <input className="search" autoFocus placeholder="Find a term…" value={q} onChange={(e) => setQ(e.target.value)} />
        {!needle && (
          <>
            <h3>Finding labels</h3>
            <dl className="gloss">
              {STATUS_ORDER.map((s) => (
                <div key={s}>
                  <dt><span className={`badge tone-${STATUS_INFO[s].tone}`}>{STATUS_INFO[s].label}</span></dt>
                  <dd>{STATUS_INFO[s].means}</dd>
                </div>
              ))}
            </dl>
            <h3>Colours</h3>
            <dl className="gloss">
              <div><dt><span className="swatch solid" /> Blue</dt><dd>The record declared its own time zone or offset, or the check passed.</dd></div>
              <div><dt><span className="swatch amber" /> Amber</dt><dd>Verify before relying on it: the time zone was assumed, or the result is a lead.</dd></div>
              <div><dt><span className="swatch red" /> Red</dt><dd>A conflict, or something unknown that the tool will not guess.</dd></div>
            </dl>
            <p className="muted">Nothing is ever shown green: an automated check can make something less doubtful, never certain.</p>
            <h3>Terms</h3>
          </>
        )}
        <dl className="gloss">
          {terms.map((g) => (
            <div key={g.term}><dt>{g.term}</dt><dd>{g.text}</dd></div>
          ))}
          {terms.length === 0 && <p className="muted">No term matches “{q}”.</p>}
        </dl>
      </div>
    </div>
  );
}
