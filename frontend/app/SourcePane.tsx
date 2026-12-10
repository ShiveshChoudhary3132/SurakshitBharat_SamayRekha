"use client";

import { useEffect, useState } from "react";
import ReviewBox from "./ReviewBox";
import SourceExcerpt from "./SourceExcerpt";
import { Diff, apiJson } from "./review";
import { Device, EventRow, PROVENANCE, fmtIst, fmtOffset, fmtUtc, fmtWidth } from "./types";

type Transform = { op: string; before: string; after: string; reason: string; ts: string; actor: string };

export default function SourcePane({ event, device, onClose, onReviewed }:
  { event: EventRow; device?: Device; onClose: () => void; onReviewed: (diff: Diff | null) => void }) {
  const [transforms, setTransforms] = useState<Transform[]>([]);

  useEffect(() => {
    let live = true;
    apiJson(`/api/events/${event.id}`)
      .then((d) => { if (live) setTransforms(d.transforms ?? []); })
      .catch(() => { if (live) setTransforms([]); });
    return () => { live = false; };
  }, [event.id, event.utc_lower, event.payload.review?.ledger_id]);

  const p = PROVENANCE[event.provenance_class];
  const p0 = event.payload;
  return (
    <aside className="source-pane">
      <header>
        <div>
          <span className={`badge tone-${p.tone}`}>{p.label}</span>
          <span className="kind">{event.kind}</span>
          <span className="muted">event #{event.id}</span>
        </div>
        <button className="link" onClick={onClose}>close ✕</button>
      </header>

      <dl className="facts">
        <dt>Raw (as in file)</dt>
        <dd><code>{event.raw_timestamp}</code></dd>
        <dt>Zone declared</dt>
        <dd>{event.tz_declaration ?? <em className="amber-text">none: not declared in the file</em>}</dd>
        <dt>UTC interval</dt>
        <dd>
          <code>{fmtUtc(event.utc_lower)}</code> → <code>{fmtUtc(event.utc_upper)}</code>{" "}
          <span className="muted">({fmtWidth(event.utc_upper - event.utc_lower)})</span>
        </dd>
        <dt>Midpoint (display)</dt>
        <dd>{fmtIst(Math.floor((event.utc_lower + event.utc_upper) / 2))}</dd>
        <dt>Zone handling</dt>
        <dd>{p0.transform ?? "none"}</dd>
        <dt>Device clock</dt>
        <dd>
          {event.device_label}
          {device && device.clock_offset_ms !== null && device.method?.startsWith("REFERENCE") &&
            <>, reference clock (server)</>}
          {device && device.clock_offset_ms !== null && !device.method?.startsWith("REFERENCE") &&
            <>, measured {fmtOffset(device.clock_offset_ms)} ± {((device.clock_sigma_ms ?? 0) / 1000).toFixed(1)} s ({device.anchor_count} anchors)</>}
          {device && device.clock_offset_ms === null &&
            <>, <em className="amber-text">offset unknown (not enough anchors)</em></>}
        </dd>
        {transforms.length > 0 && (
          <>
            <dt>Transforms</dt>
            <dd>
              {transforms.map((t, i) => {
                const b = JSON.parse(t.before), a = JSON.parse(t.after);
                return (
                  <div key={i} className="transform">
                    <b>{t.op}</b> by {t.actor}: {t.reason}
                    <div className="muted mono">
                      before {fmtUtc(b.utc_lower)} → {fmtUtc(b.utc_upper)} ({fmtWidth(b.utc_upper - b.utc_lower)})<br />
                      after&nbsp; {fmtUtc(a.utc_lower)} → {fmtUtc(a.utc_upper)} ({fmtWidth(a.utc_upper - a.utc_lower)})
                    </div>
                  </div>
                );
              })}
            </dd>
          </>
        )}
      </dl>

      <ReviewBox event={event} onDone={onReviewed} />

      <SourceExcerpt refId={event.source_ref_id} />
    </aside>
  );
}
