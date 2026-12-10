"use client";

import { useEffect, useMemo, useState } from "react";
import { FindingRow, STATUS_TONE } from "./FindingsPanel";
import { apiJson } from "./review";
import SourceExcerpt from "./SourceExcerpt";
import { activate } from "./a11y";
import { statusLabel } from "./labels";

type Entity = { key: string; name: string; statement: string | null; kind: string; names_seen: string[] };
type Sighting = { edge_id: number; event_id: number; source_ref_id: number; file: string; sha256: string;
  locator: string; reliable: boolean; dir: string; raw_timestamp: string; tz_declaration: string | null };
type Transfer = { src: string; dst: string; amount_paise: number; ref: string | null; utc_lower: number;
  utc_upper: number; reliable: boolean; sightings: Sighting[] };
type Statement = { file: string; sha256: string; owner: string; owner_name: string; reliable: boolean;
  reconcile_break: { locator: string; expected_paise: number; stated_paise: number } | null; rows: number };
type TraceRow = { key: string; name: string; kind: string; layer: number; first_reached_utc: number;
  received_max_paise: number; received_min_paise: number; sent_on_paise: number; has_statement: boolean; held_max_paise: number | null;
  note: string | null };
type Hop = { layer: number; src: string; dst: string; amount_paise: number; carried_max_paise: number; carried_min_paise: number;
  utc_lower: number; rows: { source_ref_id: number; file: string; locator: string }[] };
type Trace = { source: string; dst: string | null; seeded_paise: number; max_layer: number;
  returned_to_source_paise: number; hops: Hop[]; accounts: TraceRow[] };
type Money = { entities: Entity[]; transfers: Transfer[]; statements: Statement[];
  resolutions: { key: string; seen_as: string; in: string; locator: string; resolved_to: string; via: string }[] };

export function inr(paise: number): string {
  const r = Math.floor(paise / 100);
  const p = String(paise % 100).padStart(2, "0");
  const s = String(r);
  if (s.length <= 3) return `₹${s}.${p}`;
  const head = s.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `₹${head},${s.slice(-3)}.${p}`;
}

const ist = (ms: number) =>
  new Date(ms + 5.5 * 3600_000).toISOString().replace("T", " ").slice(0, 19) + " IST";

const RULE_LABEL: Record<string, string> = {
  "DJ-001": "pass-through", "DJ-002": "fan-in", "DJ-003": "fan-out", "DJ-004": "structuring",
  "DJ-005": "circular flow", "DJ-006": "scatter-gather", "DJ-007": "gather-scatter",
};
const NODE_W = 168, NODE_H = 54, COL_GAP = 150, ROW_GAP = 16, PAD = 16;

type Pair = { id: string; src: string; dst: string; transfers: Transfer[]; total: number; dashed: boolean };

function layout(entities: Entity[], pairs: Pair[]) {
  const keys = entities.map((e) => e.key);
  const kindOf = new Map(entities.map((e) => [e.key, e.kind]));
  const out = new Map<string, Pair[]>();
  const first = new Map<string, number>();
  for (const p of pairs) {
    if (!out.has(p.src)) out.set(p.src, []);
    out.get(p.src)!.push(p);
    const t = Math.min(...p.transfers.map((x) => x.utc_lower));
    for (const k of [p.src, p.dst]) first.set(k, Math.min(first.get(k) ?? Infinity, t));
  }
  // Depth-first from the earliest-active accounts; an edge back onto the current path closes a cycle.
  const back = new Set<string>();
  const state = new Map<string, number>();
  const order = [...keys].sort((a, b) => (first.get(a) ?? 0) - (first.get(b) ?? 0));
  const visit = (k: string) => {
    state.set(k, 1);
    for (const p of out.get(k) ?? []) {
      if (state.get(p.dst) === 1) back.add(p.id);
      else if (!state.get(p.dst)) visit(p.dst);
    }
    state.set(k, 2);
  };
  order.forEach((k) => !state.get(k) && visit(k));
  const fwd = pairs.filter((p) => !back.has(p.id));
  const rank = new Map<string, number>(keys.map((k) => [k, 0]));
  for (let i = 0; i < keys.length; i++)
    for (const p of fwd) rank.set(p.dst, Math.max(rank.get(p.dst)!, rank.get(p.src)! + 1));
  // pure sources sit one column before what they pay into
  for (const k of keys) {
    if (fwd.some((p) => p.dst === k)) continue;
    const succ = fwd.filter((p) => p.src === k).map((p) => rank.get(p.dst)!);
    if (succ.length) rank.set(k, Math.max(0, Math.min(...succ) - 1));
  }
  const cols = new Map<number, string[]>();
  for (const k of keys) {
    const r = rank.get(k)!;
    if (!cols.has(r)) cols.set(r, []);
    cols.get(r)!.push(k);
  }
  const pos = new Map<string, { x: number; y: number }>();
  const ncols = Math.max(...Array.from(cols.keys())) + 1;
  let maxRows = 0;
  for (let c = 0; c < ncols; c++) {
    const col = cols.get(c) ?? [];
    const bary = (k: string) => {
      const ys = fwd.filter((p) => p.dst === k && pos.has(p.src)).map((p) => pos.get(p.src)!.y);
      return ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : (first.get(k) ?? 0) / 1e9;
    };
    const ext = (k: string) => (kindOf.get(k) === "account" ? 0 : 1);  // merchants, ATM, billers last
    col.sort((a, b) => ext(a) - ext(b) || bary(a) - bary(b) || (first.get(a) ?? 0) - (first.get(b) ?? 0));
    col.forEach((k, i) => pos.set(k, { x: PAD + c * (NODE_W + COL_GAP), y: PAD + i * (NODE_H + ROW_GAP) }));
    maxRows = Math.max(maxRows, col.length);
  }
  return { pos, back, width: PAD * 2 + ncols * NODE_W + (ncols - 1) * COL_GAP,
    height: PAD * 2 + maxRows * (NODE_H + ROW_GAP) + 60 };
}

const label = (p: Pair) => `${inr(p.total)}${p.transfers.length > 1 ? ` (${p.transfers.length})` : ""}`;

/** Curve per account pair; each label slides along its curve to the first spot that does not
 *  collide with a label already placed. */
function edgeGeometry(pairs: Pair[], pos: Map<string, { x: number; y: number }>, back: Set<string>) {
  // obstacles: node boxes (centre x/y, width, height) plus labels already placed
  const boxes: { x: number; y: number; w: number; h: number }[] = Array.from(pos.values()).map((n) => (
    { x: n.x + NODE_W / 2, y: n.y + NODE_H / 2, w: NODE_W, h: NODE_H }));
  const free = (x: number, y: number, w: number) =>
    boxes.every((b) => Math.abs(b.x - x) > (b.w + w) / 2 + 3 || Math.abs(b.y - (y - 4)) > (b.h + 13) / 2);
  const bottom = Math.max(...Array.from(pos.values()).map((n) => n.y + NODE_H));
  const at = (t: number, a: number, b: number, c: number, d: number) =>
    (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d;
  // biggest amounts get first pick of label spots
  const order = [...pairs].sort((x, y) => y.total - x.total);
  const out = order.map((p) => {
    const a = pos.get(p.src)!, b = pos.get(p.dst)!;
    let P: number[][], d: string;
    if (back.has(p.id) || b.x <= a.x) {
      // return flow: down under every node, back left, then into the target's left side
      const x1 = a.x + NODE_W / 2, y1 = a.y + NODE_H, drop = bottom + 40;
      const gx = b.x - COL_GAP / 3, y2 = b.y + NODE_H / 2;
      d = `M${x1},${y1} L${x1},${drop - 10} Q${x1},${drop} ${x1 - 10},${drop} L${gx + 10},${drop}` +
          ` Q${gx},${drop} ${gx},${drop - 10} L${gx},${y2 + 10} Q${gx},${y2} ${gx + 10},${y2} L${b.x - 2},${y2}`;
      P = [[x1, drop], [x1, drop], [gx, drop], [gx, drop]];  // label runs along the bottom leg
    } else {
      const x1 = a.x + NODE_W, y1 = a.y + NODE_H / 2, x2 = b.x - 2, y2 = b.y + NODE_H / 2;
      P = [[x1, y1], [x1 + COL_GAP / 2, y1], [x2 - COL_GAP / 2, y2], [x2, y2]];
      d = `M${P[0]} C${P[1]} ${P[2]} ${P[3]}`;
    }
    const w = label(p).length * 6.6;
    const ts = [0.5];
    for (let k = 1; k <= 8; k++) ts.push(0.5 + k * 0.05, 0.5 - k * 0.05);
    let lx = 0, ly = 0, placed = false;
    for (const t of ts) {
      lx = at(t, P[0][0], P[1][0], P[2][0], P[3][0]);
      ly = at(t, P[0][1], P[1][1], P[2][1], P[3][1]) - 4;
      if (free(lx, ly, w)) { placed = true; break; }
    }
    if (placed) boxes.push({ x: lx, y: ly - 4, w, h: 13 });
    return { p, d, lx, ly, placed };
  });
  return pairs.map((p) => out.find((o) => o.p === p)!);  // draw in original order
}

export default function MoneyPanel({ findings, onShowFinding }:
  { findings: FindingRow[]; onShowFinding: (f: FindingRow) => void }) {
  const [m, setM] = useState<Money | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState<{ pair?: Pair; entity?: Entity } | null>(null);
  const [trace, setTrace] = useState<Trace | null>(null);
  const [hop, setHop] = useState<Hop | null>(null);

  const [traceErr, setTraceErr] = useState<string | null>(null);
  const runTrace = (source: string, dst?: string) => {
    const q = new URLSearchParams({ source, ...(dst ? { dst } : {}) });
    setTraceErr(null);
    // A failed trace is reported next to its button; it must not replace the whole money graph.
    apiJson<Trace>(`/api/money/trace?${q}`)
      .then((t) => { setTrace(t); setHop(null); setSel(null); })
      .catch((e) => setTraceErr(e instanceof Error ? e.message : String(e)));
  };

  useEffect(() => {
    let live = true;
    apiJson<Money>("/api/money")
      .then((d) => { if (live) { setM(d); setErr(null); } })
      .catch((e) => { if (live) setErr(e instanceof Error ? e.message : String(e)); });
    return () => { live = false; };
  }, [findings]);

  const pairs = useMemo<Pair[]>(() => {
    if (!m) return [];
    const g = new Map<string, Pair>();
    for (const t of m.transfers) {
      const id = `${t.src}→${t.dst}`;
      if (!g.has(id)) g.set(id, { id, src: t.src, dst: t.dst, transfers: [], total: 0, dashed: true });
      const p = g.get(id)!;
      p.transfers.push(t);
      p.total += t.amount_paise;
      p.dashed = p.dashed && !t.reliable;
    }
    return Array.from(g.values());
  }, [m]);

  const dj = findings.filter((f) => f.module === "dhanjaal");
  const flagsFor = (key: string) => dj.filter((f) => f.basis.entity === key ||
    (f.basis.cycle ?? []).includes(key));
  // What marks an account on the graph: a finding a reviewer dismissed as a false alarm no longer
  // does, as on the timeline. It is still listed, marked dismissed, when the account is opened.
  const liveFlagsFor = (key: string) => flagsFor(key).filter((f) => f.review?.state !== "DISMISSED");

  if (err && !m) return <div className="error banner">Money trail unavailable: {err}</div>;
  if (!m) return <div className="empty muted">Loading money trail…</div>;
  if (!m.entities.length) return <div className="empty muted">No bank statements in this case.</div>;

  const { pos, back, width, height } = layout(m.entities, pairs);
  const traced = new Set(trace?.hops.map((h) => `${h.src}→${h.dst}`) ?? []);
  const reached = new Set([...(trace?.accounts.map((a) => a.key) ?? []), ...(trace ? [trace.source] : [])]);
  const ent = new Map(m.entities.map((e) => [e.key, e]));

  return (
    <div className={sel || trace ? "clock-layout" : "clock-layout single"}>
      <section className="clock-left money-left">
        <div className="strip" style={{ padding: "8px 0", flexWrap: "wrap" }}>
          {m.statements.map((s) => (
            <span key={s.file} className={`badge ${s.reliable ? "tone-solid" : "tone-amber"}`}
                  title={s.reconcile_break ? `breaks at ${s.reconcile_break.locator}` : "balances reconcile"}>
              {s.file}: {s.owner_name} · {s.rows} rows · {s.reliable ? "balances reconcile" : "unreliable, verify manually"}
            </span>
          ))}
        </div>
        <p className="muted module-note">
          Each arrow is money between two accounts, from the statement rows that show it. Solid: at least one
          statement that reconciles shows it. <span className="amber-text">Dashed amber</span>: only an unreliable
          statement shows it, so verify manually. Accounts are matched across statements by bank code, last 4 digits
          and holder name. Highlighted accounts carry Dhan-Jaal findings, which are patterns to review, not conclusions.
          Click an arrow to open the statement rows behind it, or an account for its statement and findings.
        </p>
        <div className="money-scroll">
          <svg width={width} height={height} className="money-graph">
            <defs>
              <marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
                <path d="M0,0 L10,5 L0,10 z" fill="var(--solid)" />
              </marker>
              <marker id="arr-a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
                <path d="M0,0 L10,5 L0,10 z" fill="var(--amber)" />
              </marker>
            </defs>
            {edgeGeometry(pairs, pos, back).map(({ p, d, lx, ly, placed }) => {
              const on = sel?.pair?.id === p.id;
              return (
                <g key={p.id} className={`medge${on ? " on" : ""}${trace && !traced.has(p.id) ? " dim" : ""}`}
                   aria-label={`${ent.get(p.src)?.name ?? p.src} to ${ent.get(p.dst)?.name ?? p.dst}: ${label(p)}`}
                   {...activate(() => { setTrace(null); setTraceErr(null); setSel({ pair: p }); })}>
                  <title>{`${label(p)}${p.dashed ? " (only from an unreliable statement)" : ""}`}</title>
                  <path d={d} className="hit" />
                  <path d={d} fill="none" stroke={p.dashed ? "var(--amber)" : "var(--solid)"}
                        strokeWidth={on ? 3 : 1.6} strokeDasharray={p.dashed ? "6 4" : undefined}
                        markerEnd={`url(#${p.dashed ? "arr-a" : "arr"})`} />
                  {placed && <text x={lx} y={ly} textAnchor="middle" className="elabel">{label(p)}</text>}
                </g>
              );
            })}
            {m.entities.map((e) => {
              const p = pos.get(e.key)!;
              const flags = liveFlagsFor(e.key);
              const acct = e.kind === "account";
              return (
                <g key={e.key} transform={`translate(${p.x},${p.y})`}
                   className={`mnode${trace && !reached.has(e.key) ? " dim" : ""}`}
                   aria-label={`${e.name} (${e.key})${flags.length ? ", has findings" : ""}`}
                   {...activate(() => { setTrace(null); setTraceErr(null); setSel({ entity: e }); })}>
                  <rect width={NODE_W} height={NODE_H} rx={6}
                        className={`${e.statement ? "owner" : ""} ${flags.length ? "flagged" : ""}
                                    ${sel?.entity?.key === e.key ? "on" : ""}`} />
                  <text x={8} y={18} className="nname">{e.name.length > 22 ? e.name.slice(0, 21) + "…" : e.name}</text>
                  <text x={8} y={32} className="nsub">
                    {acct ? `${e.key.split(":")[0]} ..${e.key.split(":")[1]}` : e.kind}
                    {e.statement ? " · statement" : ""}
                  </text>
                  {flags.length > 0 && (
                    <text x={8} y={47} className="nflag">
                      {Array.from(new Set(flags.map((f) => RULE_LABEL[f.rule_id] ?? f.rule_id))).join(" · ")}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        </div>
      </section>

      {trace && !sel && <aside className="source-pane">
        <header>
          <div><b>Money out of {ent.get(trace.source)?.name}</b>
            {trace.dst && <> to {ent.get(trace.dst)?.name}</>}</div>
          <button className="link" onClick={() => setTrace(null)}>close ✕</button>
        </header>
        <p className="muted">
          {inr(trace.seeded_paise)} followed forward through {trace.max_layer} layer(s). Money moves on only after it
          arrived. <i>At most</i> assumes each payment carries traced money first. <i>At least</i> is what the
          printed balances force through (lowest intermediate balance rule): if an account&apos;s balance never fell
          below its own money, nothing is forced and it shows ₹0.00. An account not listed was not reached through
          these statements.
        </p>
        <table className="trace">
          <thead><tr><th>Layer</th><th>Account</th><th className="num">At least</th><th className="num">At most</th>
            <th className="num">Paid on</th><th>First reached</th></tr></thead>
          <tbody>
            {trace.accounts.map((a) => (
              <tr key={a.key}>
                <td>{a.layer}</td>
                <td>{a.name}<div className="muted small"><code>{a.key}</code></div>
                  {a.note && <div className={a.kind === "account" ? "amber-text small" : "muted small"}>{a.note}</div>}</td>
                <td className="num">{inr(a.received_min_paise)}</td>
                <td className="num">{inr(a.received_max_paise)}</td>
                <td className="num">{a.sent_on_paise ? inr(a.sent_on_paise) : "none"}</td>
                <td className="muted">{ist(a.first_reached_utc)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {trace.returned_to_source_paise > 0 && (
          <p className="muted">{inr(trace.returned_to_source_paise)} at most came back to the starting account.</p>)}
        <h4>Hops</h4>
        {trace.hops.map((h, i) => (
          <div key={i} className={`hop${hop === h ? " on" : ""}`}>
            {/* Only the summary line toggles, so selecting text in the opened excerpt does not close it. */}
            <div {...activate(() => setHop(hop === h ? null : h))} aria-expanded={hop === h}>
            <span className="muted">L{h.layer}</span> {ent.get(h.src)?.name} → {ent.get(h.dst)?.name}:{" "}
            {inr(h.amount_paise)}
            <span className="muted"> · traced {h.carried_min_paise === h.carried_max_paise ? inr(h.carried_max_paise)
              : `${inr(h.carried_min_paise)} – ${inr(h.carried_max_paise)}`}</span>
            <span className="muted"> · {h.rows.map((r) => `${r.file} ${r.locator}`).join(", ")}</span>
            </div>
            {hop === h && <SourceExcerpt refId={h.rows[0].source_ref_id} context={2} compact />}
          </div>
        ))}
      </aside>}

      {sel && <aside className="source-pane">
        {traceErr && <div className="error">Trace failed: {traceErr}</div>}
        {sel?.pair && (
          <>
            <header>
              <div><b>{ent.get(sel.pair.src)?.name} → {ent.get(sel.pair.dst)?.name}</b></div>
              <button className="link" onClick={() => setSel(null)}>close ✕</button>
            </header>
            <p className="muted">{sel.pair.transfers.length} transfer(s), {inr(sel.pair.total)} in total
              {sel.pair.dashed && <span className="amber-text"> · only from an unreliable statement: verify manually</span>}</p>
            {ent.get(sel.pair.src)?.kind === "account" && (
              <p><button onClick={() => runTrace(sel.pair!.src, sel.pair!.dst)}>Trace this money onward</button></p>)}
            {sel.pair.transfers.map((t, i) => (
              <div key={i} className="transfer">
                <h4>{inr(t.amount_paise)} · ref <code>{t.ref ?? "none"}</code> · {ist(t.utc_lower)}</h4>
                {t.sightings.map((s) => (
                  <div key={s.edge_id}>
                    <div className="muted">
                      edge #{s.edge_id} · {s.dir === "DR" ? "debit" : "credit"} row in <b>{s.file}</b>{" "}
                      <code>{s.locator}</code> · printed <code>{s.raw_timestamp}</code>
                      {!s.reliable && <span className="badge tone-amber" style={{ marginLeft: 6 }}>unreliable statement</span>}
                    </div>
                    <SourceExcerpt refId={s.source_ref_id} context={3} compact />
                  </div>
                ))}
              </div>
            ))}
          </>
        )}
        {sel?.entity && (() => {
          const e = sel.entity;
          const st = m.statements.find((s) => s.owner === e.key);
          const res = m.resolutions.filter((r) => r.key === e.key);
          return (
            <>
              <header>
                <div><b>{e.name}</b> <code>{e.key}</code></div>
                <button className="link" onClick={() => setSel(null)}>close ✕</button>
              </header>
              <p className="muted">
                {st ? <>Statement supplied: <b>{st.file}</b> ({st.rows} rows,{" "}
                  {st.reliable ? "balances reconcile" : <span className="amber-text">unreliable, verify manually:
                    breaks at {st.reconcile_break?.locator}, stated {inr(st.reconcile_break?.stated_paise ?? 0)} vs
                    computed {inr(st.reconcile_break?.expected_paise ?? 0)}</span>})</>
                  : "No statement for this account: known only from the counterparty side."}
              </p>
              {e.names_seen.length > 1 && <p className="muted">Written as: {e.names_seen.join(" · ")}</p>}
              {e.kind === "account" && pairs.some((p) => p.src === e.key) && (
                <p><button onClick={() => runTrace(e.key)}>Trace money out of this account</button></p>)}
              {res.length > 0 && (
                <>
                  <h4>Matched across statements</h4>
                  {res.map((r, i) => (
                    <div key={i} className="muted">&apos;{r.seen_as}&apos; in {r.in} <code>{r.locator}</code> →{" "}
                      {r.resolved_to} (bank code + last 4 + name)</div>
                  ))}
                </>
              )}
              <h4>Findings</h4>
              {flagsFor(e.key).length === 0 && <div className="muted">none</div>}
              {flagsFor(e.key).map((f) => (
                <div key={f.id} className={f.review?.state === "DISMISSED" ? "finding dismissed" : "finding"}
                     {...activate(() => onShowFinding(f))}>
                  <span className={`badge tone-${STATUS_TONE[f.status]}`}>{statusLabel(f.status)}</span>
                  {f.review && <span className={`rstate ${f.review.state.toLowerCase()}`}>{f.review.state === "DISMISSED" ? "dismissed" : "accepted"}</span>}
                  <code className="rule">{f.rule_id}</code>
                  <span className="ftitle">{f.title}</span>
                </div>
              ))}
            </>
          );
        })()}
      </aside>}
    </div>
  );
}
