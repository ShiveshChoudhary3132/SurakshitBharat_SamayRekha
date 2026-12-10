"use client";

import { useEffect, useRef } from "react";
import { DEVICE_NAMES, EventRow, PROVENANCE, fmtUtc, fmtWidth } from "./types";

type Props = {
  events: EventRow[];
  selectedId: number | null;
  onSelect: (id: number | null) => void;
  flagged?: Map<number, string>;
  /** Changes when a new analysis is loaded: only then does the view jump to the busiest day.
   *  Filtering the events (search, hidden rows) keeps the current zoom. */
  windowKey?: number;
};

const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

/**
 * vis-timeline wrapper. Each event is a point at the interval midpoint; the selected event's
 * full uncertainty interval is drawn as an amber background band. Axis is displayed in IST
 * (UTC+05:30) for display only, data stays UTC intervals.
 */
export default function Timeline({ events, selectedId, onSelect, flagged, windowKey = 0 }: Props) {
  const fittedFor = useRef<number | null>(null);
  const host = useRef<HTMLDivElement>(null);
  const tl = useRef<any>(null);
  const items = useRef<any>(null);
  const groups = useRef<any>(null);
  const drawn = useRef(false);
  const onSelectRef = useRef(onSelect);
  const clicked = useRef<number | null>(null); // selection made on the timeline itself
  const selectedRef = useRef(selectedId);
  const eventsRef = useRef(events);
  eventsRef.current = events;
  selectedRef.current = selectedId;
  onSelectRef.current = onSelect;

  useEffect(() => {
    let disposed = false;
    (async () => {
      const vis: any = await import("vis-timeline/standalone");
      if (disposed || !host.current) return;
      items.current = new vis.DataSet([]);
      groups.current = new vis.DataSet([]);
      tl.current = new vis.Timeline(host.current, items.current, groups.current, {
        stack: true,
        height: "100%",
        verticalScroll: true,
        zoomKey: "ctrlKey",
        zoomMin: 60_000,
        orientation: { axis: "top", item: "top" },
        moment: (d: any) => vis.moment(d).utcOffset("+05:30"),
        tooltip: { followMouse: true, overflowMethod: "cap" },
        margin: { item: { horizontal: 2, vertical: 4 } },
        onInitialDrawComplete: () => {
          drawn.current = true;
          if (selectedRef.current !== null) bringIntoView(selectedRef.current);
          else openOnBusiestDay();
        },
      });
      // vis-timeline 7.7.3: chips drawn during the first (fit-all) draw that fall outside the
      // window set right after it stay attached, pinned at the left edge, because their group no
      // longer lists them as visible. Hide any such chip after each redraw (pinned version, private API).
      const t = tl.current;
      t.on("changed", () => {
        for (const it of Object.values(t.itemSet?.items ?? {}) as any[])
          if (it.displayed && it.parent && !it.parent.visibleItems.includes(it)) it.hide();
      });
      tl.current.on("select", (p: { items: (number | string)[] }) => {
        const id = p.items.find((x) => typeof x === "number");
        clicked.current = id === undefined ? null : (id as number);
        onSelectRef.current(clicked.current);
      });
      // The latest render: props may have changed while vis-timeline was loading.
      renderRef.current();
    })();
    return () => {
      disposed = true;
      tl.current?.destroy();
      tl.current = null;
      drawn.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /** Selection from elsewhere (e.g. a finding): bring the chip into view on both axes. */
  function bringIntoView(id: number) {
    const t = tl.current;
    if (!t) return;
    try { t.focus(id, { animation: false }); } catch { /* not rendered yet */ }
    // vis-timeline 7.7.3 has no public vertical-scroll API and only renders chips of groups in
    // view: (1) scroll to the item's group by its layout offset, then (2) centre the chip once
    // rendered. Private members of a pinned version; failure just leaves the horizontal focus.
    setTimeout(() => {
      try {
        const g = t.itemsData?.get(id)?.group;
        const grp = g !== undefined ? t.itemSet?.groups?.[g] : undefined;
        if (grp) { t._setScrollTop(-Math.max(0, grp.top - 10)); t._redraw(); }
      } catch { return; }
      setTimeout(() => {
        const el = host.current?.querySelector(".vis-item.vis-point.vis-selected");
        const panel = host.current?.querySelector(".vis-panel.vis-center");
        if (!el || !panel) return;
        const r = el.getBoundingClientRect(), p = panel.getBoundingClientRect();
        t._setScrollTop(t._getScrollTop() - ((r.top + r.height / 2) - (p.top + p.height / 2)));
        t._redraw();
      }, 80);
    }, 120);
  }

  function render() {
    if (!items.current) return;
    const labels = Array.from(new Set(events.map((e) => e.device_label ?? "other")));
    const order = ["handset", "camera", "dvr", "telco_A"];
    labels.sort((a, b) => (order.indexOf(a) + 99) % 99 - (order.indexOf(b) + 99) % 99);
    // Update in place: clearing and re-adding groups orphans already-drawn chips, which then stay
    // pinned at the left edge after the window moves (vis-timeline 7.7).
    // Group content is HTML; a label not in DEVICE_NAMES comes from the evidence and is escaped.
    const gs = labels.map((l, i) => ({ id: l, content: DEVICE_NAMES[l] ?? esc(l), order: i }));
    groups.current.remove(groups.current.getIds().filter((g: string) => !labels.includes(g)));
    groups.current.update(gs);
    const data: any[] = events.map((e) => {
      const p = PROVENANCE[e.provenance_class];
      const pl = e.payload;
      const label =
        e.kind === "DVR_MOTION" ? `${pl.channel} ${pl.zone ?? ""}${pl.corr ? " ◆" : ""}`
        : e.kind === "PHOTO" ? `photo ${pl.file}${pl.corr ? " ◆" : ""}`
        : e.kind === "FILE_MTIME" ? `mtime ${pl.file}`
        : e.kind === "SEIZURE" ? `seized (memo) ${e.raw_timestamp}`
        : e.kind === "CALL" ? `call ${pl.direction ?? pl.call_type ?? ""} ${e.counterparty === pl.subscriber ? e.actor : (pl.other_party ?? e.counterparty ?? "")} ${pl.duration_s}s`
        : `${e.actor ?? "?"}: ${(pl.text ?? "").slice(0, 28)}`;
      return {
        id: e.id,
        group: e.device_label ?? "other",
        type: "point",
        start: Math.floor((e.utc_lower + e.utc_upper) / 2),
        className: `ev tone-${p.tone}` + (flagged?.has(e.id) ? ` flag-${flagged.get(e.id)}` : "")
          + (e.payload.review?.state === "REJECTED" ? " rejected" : ""),
        content: `<span class="raw">${esc(e.raw_timestamp)}</span> ${esc(label)}`,
        title:
          `<b>raw:</b> ${esc(e.raw_timestamp)}<br>` +
          `<b>UTC interval:</b> ${fmtUtc(e.utc_lower)} → ${fmtUtc(e.utc_upper)} (${fmtWidth(e.utc_upper - e.utc_lower)})<br>` +
          `<b>zone:</b> ${esc(e.payload.transform ?? "none")}<br>` +
          (e.payload.clock_correction ? `<b>clock:</b> ${esc(e.payload.clock_correction)}<br>` : "") +
          `<b>confidence:</b> ${p.label}` +
          (flagged?.has(e.id) ? `<br><b>finding:</b> ${flagged.get(e.id)}, see Findings` : ""),
      };
    });
    const sel = events.find((e) => e.id === selectedId);
    if (sel) {
      data.push({
        id: "interval-band",
        group: sel.device_label ?? "other",
        type: "background",
        start: sel.utc_lower,
        end: sel.utc_upper,
        className: "interval-band",
      });
    }
    const keep = new Set(data.map((d) => d.id));
    items.current.remove(items.current.getIds().filter((i: number | string) => !keep.has(i)));
    items.current.update(data);
    if (selectedId !== null) tl.current?.setSelection([selectedId]);
  }

  const renderRef = useRef(render);
  renderRef.current = render;

  /** Open on the busiest 24 h (the incident day); the user can zoom out to see the rest. */
  function openOnBusiestDay() {
    const evs = eventsRef.current;
    if (!tl.current || !evs.length) return;
    const mids = evs.map((e) => (e.utc_lower + e.utc_upper) / 2).sort((a, b) => a - b);
    const DAY = 24 * 3600_000;
    let best = [mids[0], mids[0]], n = 0;
    for (let i = 0, j = 0; i < mids.length; i++) {
      while (mids[j] < mids[i] - DAY) j++;
      if (i - j + 1 > n) { n = i - j + 1; best = [mids[j], mids[i]]; }
    }
    const start = best[0] - 1800_000, end = best[1] + 1800_000;
    // Before vis-timeline's first draw its own one-off fit would override this window, so the
    // first call is made from onInitialDrawComplete (setting start/end options instead can leave
    // the timeline hidden: it waits for a range change that never comes).
    if (!drawn.current) return;
    tl.current.setWindow(start, end, { animation: false });
  }

  useEffect(() => {
    render();
    if (events.length && fittedFor.current !== windowKey) {
      fittedFor.current = windowKey;
      if (selectedId === null) openOnBusiestDay();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events, windowKey]);

  useEffect(() => {
    render();
    if (selectedId !== null && clicked.current !== selectedId) bringIntoView(selectedId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, flagged?.size]);

  return <div ref={host} className="timeline-host" />;
}
