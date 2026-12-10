"use client";

import { Device, fmtOffset } from "./types";

/** One row per device clock: a bar from zero (true time) to the measured offset, with its ±σ
 *  drawn as a whisker. Reference clocks sit on the zero line; unknown offsets say so. */
export default function OffsetChart({ devices, onPick, picked }:
  { devices: Device[]; onPick?: (label: string) => void; picked?: string | null }) {
  const rows = [...devices].sort((a, b) => {
    const r = (d: Device) => (d.method?.startsWith("REFERENCE") ? 1 : 0);
    return r(a) - r(b) || a.label.localeCompare(b.label);
  });
  const max = Math.max(60_000, ...rows.map((d) => Math.abs(d.clock_offset_ms ?? 0) + (d.clock_sigma_ms ?? 0)));
  const W = 640, L = 96, R = 170, H = 30, mid = L + (W - L - R) / 2, half = (W - L - R) / 2;
  const x = (ms: number) => mid + (ms / max) * half;
  const ticks = niceTicks(max);
  return (
    <svg className="offset-chart" viewBox={`0 0 ${W} ${rows.length * H + 34}`} role="img"
         aria-label="Clock offset of each device against true time">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={6} y2={rows.length * H + 8} className={t === 0 ? "zero" : "tick"} />
          <text x={x(t)} y={rows.length * H + 24} textAnchor="middle" className="tlabel">
            {t === 0 ? "true time" : `${t > 0 ? "+" : "−"}${Math.abs(t) / 60_000} min`}
          </text>
        </g>
      ))}
      {rows.map((d, i) => {
        const y = 8 + i * H;
        const ref = d.method?.startsWith("REFERENCE");
        const off = d.clock_offset_ms;
        const cls = picked === d.label ? "row on" : "row";
        return (
          <g key={d.id} className={cls} onClick={onPick ? () => onPick(d.label) : undefined}
             style={onPick ? { cursor: "pointer" } : undefined}>
            <rect x={0} y={y - 2} width={W} height={H - 4} className="rowbg" />
            <text x={L - 10} y={y + H / 2 - 2} textAnchor="end" className="dname">{d.label}</text>
            {ref && <><circle cx={mid} cy={y + H / 2 - 4} r={4} className="refdot" />
              <text x={W - 4} y={y + H / 2} textAnchor="end" className="vlabel muted-fill">reference (0)</text></>}
            {!ref && off === null && <text x={W - 4} y={y + H / 2} textAnchor="end" className="vlabel red-fill">unknown: too few anchors</text>}
            {!ref && off !== null && (
              <>
                <rect x={Math.min(x(0), x(off))} y={y + 4} width={Math.max(2, Math.abs(x(off) - x(0)))} height={H - 16}
                      className="bar" rx={2} />
                {(d.clock_sigma_ms ?? 0) > 0 && (
                  <line x1={x(off - d.clock_sigma_ms!)} x2={x(off + d.clock_sigma_ms!)} y1={y + H / 2 - 4} y2={y + H / 2 - 4}
                        className="whisker" />
                )}
                <text x={W - 4} y={y + H / 2} textAnchor="end" className="vlabel">
                  {fmtOffset(off)} ± {((d.clock_sigma_ms ?? 0) / 1000).toFixed(1)} s
                </text>
              </>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function niceTicks(max: number): number[] {
  const step = [60_000, 120_000, 300_000, 600_000, 1_800_000, 3_600_000].find((s) => max / s <= 3) ?? 3_600_000;
  const out = [];
  for (let t = -Math.floor(max / step) * step; t <= max; t += step) out.push(t);
  return out;
}
