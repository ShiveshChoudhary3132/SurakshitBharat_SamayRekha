"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useState } from "react";
import ClockPanel from "./ClockPanel";
import DiffPanel from "./DiffPanel";
import ExportPanel from "./ExportPanel";
import FindingsPanel, { FindingFilter, FindingRow, NO_FILTER } from "./FindingsPanel";
import Glossary from "./Glossary";
import LedgerPanel from "./LedgerPanel";
import MoneyPanel from "./MoneyPanel";
import Overview, { IngestFile } from "./Overview";
import SourcePane from "./SourcePane";
import { TABS, Tab } from "./labels";
import { Diff, postJson } from "./review";
import UploadDialog from "./UploadDialog";
import { API_BASE, DEMO_CASE, apiFetch, isUpload, setCurrentCase } from "./api";
import { Anchor, Device, EventRow } from "./types";

const Timeline = dynamic(() => import("./Timeline"), { ssr: false });
const LAST_INGEST = "sr.lastIngest";  // + ":" + case id: the last load's file list, per case
const MY_CASE = "sr.uploadCase";        // the visitor's own upload, if any; the demo otherwise

const DEVICE_SHORT: Record<string, string> = {
  handset: "Handset", camera: "Camera", dvr: "CCTV / DVR", telco_A: "Telco", other: "Documents",
  bank_CUBK: "Bank CUBK", bank_NGCB: "Bank NGCB", bank_DPBK: "Bank DPBK",
};

/** Fields a timeline search looks at. "Anywhere" covers both sides of a message or call, so a
 *  person's name also finds what was sent to them. Each field is matched on its own. */
function searchFields(e: EventRow, scope: "any" | "from" | "to" | "text"): string[] {
  const text = [e.payload.text ?? "", e.payload.narration ?? ""];
  // a bank row names its account holder separately: a debit is sent by them, a credit received
  const holder = e.payload.owner_name ?? "";
  const from = [e.actor ?? "", e.kind === "TXN" && e.payload.dir === "DR" ? holder : ""];
  const to = [e.counterparty ?? "", e.kind === "TXN" && e.payload.dir === "CR" ? holder : ""];
  if (scope === "from") return from;
  if (scope === "to") return to;
  if (scope === "text") return text;
  return [e.raw_timestamp, ...from, ...to, holder, e.file_name, e.payload.file ?? "", e.kind, ...text];
}

type Health = { demo_readonly: boolean; upload: { max_mb: number; max_files: number; ttl_hours: number | null } };

export default function Home() {
  const [caseId, setCaseId] = useState(DEMO_CASE);
  const CASE = caseId;
  const [ready, setReady] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);
  const [uploading, setUploading] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [myUpload, setMyUpload] = useState<string | null>(null);  // kept while viewing the demo
  const [events, setEvents] = useState<EventRow[]>([]);
  const [devices, setDevices] = useState<Device[]>([]);
  const [anchors, setAnchors] = useState<Anchor[]>([]);
  const [files, setFiles] = useState<IngestFile[]>([]);
  const [integrity, setIntegrity] = useState<{ changed: string[]; missing: string[]; restored?: string[] } | null>(null);
  const [findings, setFindings] = useState<FindingRow[]>([]);
  const [skipped, setSkipped] = useState<Record<string, string>>({});
  const [selected, setSelected] = useState<number | null>(null);
  const [tab, setTabState] = useState<Tab>("overview");
  const [focusFinding, setFocusFinding] = useState<string | null>(null);
  const [fFilter, setFFilter] = useState<FindingFilter>(NO_FILTER);
  const [diff, setDiff] = useState<Diff | null>(null);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [gloss, setGloss] = useState(false);
  // timeline filters
  const [tq, setTq] = useState("");
  const [tscope, setTscope] = useState<"any" | "from" | "to" | "text">("any");
  const [hiddenLanes, setHiddenLanes] = useState<Set<string>>(new Set());
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  // Bumped by each ingest. The ledger, money and export panels fetch their own data when they
  // mount; keying them on this makes an open panel reload instead of showing the previous run.
  const [ingestRun, setIngestRun] = useState(0);

  /** Pages are addressable (#findings, #money, ...) so reload and the browser's Back button work. */
  const setTab = useCallback((t: Tab) => {
    setTabState(t);
    if (typeof window !== "undefined" && window.location.hash !== `#${t}`) history.pushState(null, "", `#${t}`);
  }, []);
  useEffect(() => {
    const read = () => {
      const h = window.location.hash.slice(1) as Tab;
      if (TABS.some((x) => x.id === h)) setTabState(h);
    };
    read();
    window.addEventListener("hashchange", read);
    window.addEventListener("popstate", read);
    // The site opens on the demo until the visitor uploads a folder; after that, on their upload.
    const mine = localStorage.getItem(MY_CASE);
    const start = mine && isUpload(mine) ? mine : DEMO_CASE;
    setMyUpload(start === DEMO_CASE ? null : start);
    setCurrentCase(start);
    setCaseId(start);
    restoreLast(start);
    setReady(true);
    apiFetch("/api/health").then((r) => r.json()).then(setHealth).catch(() => {});
    return () => { window.removeEventListener("hashchange", read); window.removeEventListener("popstate", read); };
  }, []);

  function restoreLast(c: string) {
    try {
      const last = JSON.parse(localStorage.getItem(`${LAST_INGEST}:${c}`) ?? "null");
      setFiles(last?.files ?? []); setIntegrity(last?.integrity ?? null); setSkipped(last?.skipped ?? {});
    } catch { setFiles([]); setIntegrity(null); setSkipped({}); }
  }

  /** Show another case: the demo, or the visitor's upload. Every page reloads for it. */
  function switchCase(c: string) {
    setCurrentCase(c);
    setCaseId(c);
    if (isUpload(c)) { localStorage.setItem(MY_CASE, c); setMyUpload(c); }  // the demo keeps the upload to come back to
    setSelected(null); setDiff(null); setFFilter(NO_FILTER); setTq(""); setHiddenLanes(new Set()); setOnlyFlagged(false);
    setEvents([]); setFindings([]); setDevices([]); setAnchors([]); setLoaded(false); setErr(null);
    restoreLast(c);
    setIngestRun((n) => n + 1);
  }

  function onUploaded(cid: string, report: any) {
    const sk = report.steps?.find((x: any) => x.step === "rules")?.skipped ?? {};
    localStorage.setItem(`${LAST_INGEST}:${cid}`, JSON.stringify({ case_id: cid, files: report.files, integrity: report.integrity, skipped: sk }));
    localStorage.setItem(MY_CASE, cid);
    setUploading(false);
    switchCase(cid);
    setTab("overview");
  }

  async function deleteUpload() {
    const mine = localStorage.getItem(MY_CASE);
    if (!mine || !window.confirm("Delete your uploaded folder and everything derived from it (findings, reviews, ledger, exports) from the server? This cannot be undone.")) return;
    await apiFetch(`/api/uploads/${mine}`, { method: "DELETE" }).catch(() => {});
    localStorage.removeItem(MY_CASE);
    localStorage.removeItem(`${LAST_INGEST}:${mine}`);
    setMyUpload(null);
    switchCase(DEMO_CASE);
    setNote("Your upload was deleted. Showing the demo case.");
  }

  const loadAll = useCallback(async () => {
    const [ev, dv, fd] = await Promise.all([
      apiFetch(`/api/events?case_id=${encodeURIComponent(CASE)}`),
      apiFetch(`/api/devices?case_id=${encodeURIComponent(CASE)}`),
      apiFetch(`/api/findings?case_id=${encodeURIComponent(CASE)}`),
    ]);
    if (ev.status === 404 && isUpload(CASE)) throw new Error("expired");
    if (!ev.ok || !dv.ok || !fd.ok) throw new Error("backend error");
    setFindings((await fd.json()).findings);
    setEvents((await ev.json()).events);
    const d = await dv.json();
    setDevices(d.devices);
    setAnchors(d.anchors);
  }, [CASE]);

  useEffect(() => {
    if (!ready) return;
    loadAll().then(() => setLoaded(true)).catch((e) => {
      if (String(e?.message) === "expired") {  // the server deleted it (lifetime) or restarted with an empty disk
        localStorage.removeItem(MY_CASE);
        setMyUpload(null);
        switchCase(DEMO_CASE);
        setNote("Your earlier upload is no longer on the server. Showing the demo case; upload the folder again to continue.");
        return;
      }
      setErr(API_BASE ? `The analysis service at ${API_BASE} is not reachable. It may be starting up; reload in a minute.`
        : "The analysis service is not running on port 8000. Start it with scripts/dev.ps1, then reload this page.");
    });
  }, [loadAll, ready]); // eslint-disable-line react-hooks/exhaustive-deps
  /** Reload after a review or custody action; a failure is shown, never left as an unhandled rejection. */
  const refresh = useCallback(
    () => loadAll().then(() => setErr(null)).catch((e) => setErr(`Could not reload the analysis: ${String(e)}`)),
    [loadAll]);

  async function ingestDemo() {
    setBusy(true);
    setErr(null);
    setSelected(null);
    try {
      const body = await postJson("/api/ingest", {})
        .catch((e) => { throw new Error(`ingest failed: ${e instanceof Error ? e.message : e}`); });
      setIngestRun((n) => n + 1);
      const sk = body.steps?.find((x: any) => x.step === "rules")?.skipped ?? {};
      setFiles(body.files);
      setIntegrity(body.integrity ?? null);
      setSkipped(sk);
      localStorage.setItem(`${LAST_INGEST}:${CASE}`, JSON.stringify({ case_id: CASE, files: body.files, integrity: body.integrity, skipped: sk }));
      await loadAll();
      setLoaded(true);
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(false);
    }
  }

  // Keyboard: 1–7 switch pages, ? opens the glossary (never while typing in a field).
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t?.closest?.("input:not([type=checkbox]):not([type=radio]), textarea, select") || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "?" || (e.key === "/" && e.shiftKey)) { e.preventDefault(); setGloss(true); }
      const n = Number(e.key);
      if (n >= 1 && n <= TABS.length) setTab(TABS[n - 1].id);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [setTab]);

  const sel = events.find((e) => e.id === selected) ?? null;
  const flagged = useMemo(() => {
    const m = new Map<number, string>();
    for (const f of findings) for (const id of (f.review?.state === "DISMISSED" ? [] : f.event_ids)) {
      if (f.status === "CONFLICT" || !m.has(id)) m.set(id, f.status);
    }
    return m;
  }, [findings]);
  const lanes = useMemo(() => Array.from(new Set(events.map((e) => e.device_label ?? "other"))), [events]);
  const needle = tq.trim().toLowerCase();
  const shownEvents = useMemo(() => events.filter((e) =>
    !hiddenLanes.has(e.device_label ?? "other")
    && (!onlyFlagged || flagged.has(e.id))
    && (!needle || searchFields(e, tscope).some((f) => f.toLowerCase().includes(needle)))),
    [events, hiddenLanes, onlyFlagged, flagged, needle, tscope]);
  const assumedFiles = new Set(events.filter((e) => e.provenance_class === "NAIVE_ASSUMED_IST").map((e) => e.file_name));
  const undecidedConflicts = findings.filter((f) => f.status === "CONFLICT" && !f.review).length;
  const undecided = findings.filter((f) => !f.review).length;
  // Changed or missing evidence (CUST-002/003) that no reviewer has decided on yet. Driven by the
  // findings, not the last load's report, so the banner goes away once someone records a decision.
  const openIntake = findings.filter((f) => f.module === "intake" && !f.review);
  const drift = (kind: "changed" | "missing" | "restored") => openIntake.filter((f) =>
    kind === "missing" ? f.rule_id === "CUST-003"
      : kind === "restored" ? f.rule_id === "CUST-002" && f.basis.restored
      : f.rule_id === "CUST-002" && !f.basis.restored).map((f) => f.basis.path as string);
  const unreadable = files.filter((f) => f.errors?.length);

  function openFindings(f: Partial<FindingFilter> & { status?: any }) {
    setFFilter({ ...NO_FILTER, statuses: f.status ? [f.status] : [], review: (f as any).review ?? "all" });
    setTab("findings");
  }

  return (
    <div className="shell">
      <header className="topnav">
        <div className="brand">
          <span className="wordmark">Samay-Rekha</span>
          <span className="case muted">
            {isUpload(CASE) ? "Your uploaded folder" : `Demo case ${CASE} · synthetic data`}
          </span>
        </div>
        <nav aria-label="Pages">
          {TABS.map((t, i) => (
            <button key={t.id} className={tab === t.id ? "nav on" : "nav"} onClick={() => setTab(t.id)}
                    aria-current={tab === t.id ? "page" : undefined} aria-keyshortcuts={String(i + 1)}>
              {t.label}
              {t.id === "findings" && undecidedConflicts > 0 && <span className="pill red" title="Conflicts not yet decided">{undecidedConflicts}</span>}
              {t.id === "findings" && undecidedConflicts === 0 && undecided > 0 && <span className="pill">{undecided}</span>}
              {t.id === "timeline" && events.length > 0 && <span className="pill plain">{events.length}</span>}
            </button>
          ))}
        </nav>
        <div className="top-actions">
          <button className="link" onClick={() => setGloss(true)} title="Glossary and colours (?)">Glossary <kbd>?</kbd></button>
          {isUpload(CASE) ? (
            <>
              <button className="link" onClick={() => switchCase(DEMO_CASE)}>Back to demo</button>
              <button className="link red-text" onClick={deleteUpload}>Delete upload</button>
            </>
          ) : myUpload ? (
            <button className="link" onClick={() => switchCase(myUpload)}>Your upload</button>
          ) : null}
          {!(health?.demo_readonly && !isUpload(CASE)) && (
            <button className="ghost" onClick={ingestDemo} disabled={busy}
                    title="Hashes every file again and re-runs every check. Review decisions are kept.">
              {busy ? "Reading…" : events.length ? "Re-load folder" : "Load demo folder"}
            </button>
          )}
          <button className="primary" onClick={() => setUploading(true)}>Upload evidence</button>
        </div>
      </header>

      <main className="content">
        {err && <div className="banner error" role="alert"><b>Something went wrong.</b> {err}</div>}
        {note && <div className="banner" role="status">{note} <button className="link" onClick={() => setNote(null)}>dismiss</button></div>}
        {health?.demo_readonly && !isUpload(CASE) && events.length > 0 && (
          <div className="banner" role="status">
            You are looking at the demo case, which is read-only here. Upload your own evidence folder to review findings, seal the ledger and export.
          </div>
        )}
        {openIntake.length > 0 && (
          <div className="banner error" role="alert">
            <b>Evidence has changed since it was first registered.</b>
            {drift("changed").length > 0 && <> Changed: {drift("changed").join(", ")}.</>}
            {drift("missing").length > 0 && <> Missing: {drift("missing").join(", ")}.</>}
            {drift("restored").length > 0 && <> Changed earlier and now back to the original: {drift("restored").join(", ")}.</>}
            {" "}The Section 63 export is held until a reviewer accepts or dismisses {openIntake.length > 1 ? "each one" : "it"} in Findings.
            <button className="ghost" onClick={() => openFindings({ status: "CONFLICT", review: "undecided" })}>Review</button>
          </div>)}
        {unreadable.map((f) => (
          <div key={f.sha256} className="banner error" role="alert">
            <b>{f.file_name} could not be read</b>, so none of its rows are in this analysis.{" "}
            <span className="small">{f.errors!.map((x) => `${x.adapter}: ${x.error}`).join("; ")}.</span>{" "}
            Its hash is still registered ({f.sha256.slice(0, 16)}…): compare it with the copy made at seizure.
          </div>))}


        {!loaded && !err && <p className="muted pad">Loading…</p>}
        {loaded && tab === "overview" && (
          <Overview events={events} devices={devices} findings={findings} files={files} integrity={integrity}
                    busy={busy} onIngest={ingestDemo} onGo={setTab} onFindings={openFindings}
                      onUpload={() => setUploading(true)} uploaded={isUpload(CASE)} canLoadDemo={!health?.demo_readonly} />
        )}

        {/* Every page waits for the first load, as the overview does: before it, or with the service
            down, "No events yet" / "No findings yet" would be wrong. */}
        {loaded && tab === "timeline" && (
          <div className={sel ? "split" : "split single"}>
            <section className="tl-wrap">
              {events.length > 0 && (
                <div className="tl-tools">
                  <div className="search-group">
                    <select value={tscope} onChange={(e) => setTscope(e.target.value as any)} aria-label="Where to search">
                      <option value="any">Anywhere</option>
                      <option value="from">Sent by</option>
                      <option value="to">Received by</option>
                      <option value="text">Message text</option>
                    </select>
                    <input className="search" placeholder="Search events" value={tq}
                           onChange={(e) => setTq(e.target.value)} />
                  </div>
                  <div className="chips" role="group" aria-label="Show device rows">
                    {lanes.map((l) => {
                      const off = hiddenLanes.has(l);
                      return (
                        <button key={l} className={off ? "chip lane off" : "chip lane"} aria-pressed={!off}
                                onClick={() => { const n = new Set(hiddenLanes); if (off) n.delete(l); else n.add(l); setHiddenLanes(n); }}>
                          <span className="tick" aria-hidden>{off ? "" : "✓"}</span>{DEVICE_SHORT[l] ?? l}
                        </button>);
                    })}
                  </div>
                  <label className="check">
                    <input type="checkbox" checked={onlyFlagged} onChange={(e) => setOnlyFlagged(e.target.checked)} />
                    only events with findings
                  </label>
                  {shownEvents.length !== events.length && (
                    <span className="muted small">
                      {shownEvents.length} of {events.length} shown{" "}
                      <button className="link" onClick={() => { setTq(""); setHiddenLanes(new Set()); setOnlyFlagged(false); }}>show all</button>
                    </span>)}
                </div>
              )}
              {events.length === 0 ? (
                <div className="empty">
                  No events yet. Load the demo folder or upload your own from the top right.
                </div>
              ) : (
                <Timeline events={shownEvents} selectedId={selected} onSelect={setSelected}
                          flagged={flagged} windowKey={ingestRun} />
              )}
              {events.length > 0 && (
                <div className="legend">
                  <span><i className="dot solid" /> time zone declared in the file</span>
                  <span><i className="dot amber" /> time zone assumed (IST): verify</span>
                  <span><i className="chipkey red" /> has a conflict finding</span>
                  <span><i className="chipkey amber" /> has a finding to review</span>
                  <span>◆ correlation id planted in the demo</span>
                  {assumedFiles.size > 0 && (
                    <span className="muted" title={Array.from(assumedFiles).join("\n")}>
                      {assumedFiles.size} files give no time zone (hover for the list)
                    </span>)}
                </div>
              )}
            </section>
            {sel && (
              <SourcePane key={sel.id} event={sel} device={devices.find((d) => d.label === sel.device_label)}
                          onClose={() => setSelected(null)}
                          onReviewed={async (d) => { await refresh(); if (d) setDiff(d); }} />
            )}
          </div>
        )}
        {loaded && tab === "findings" && (
          <FindingsPanel findings={findings} skipped={skipped} focusId={focusFinding} onChanged={refresh}
                         filter={fFilter} setFilter={setFFilter}
                         onShowEvent={(id) => { setSelected(id); setTab("timeline"); }} />
        )}
        {diff && <DiffPanel diff={diff} onClose={() => setDiff(null)}
                            onShowEvent={(id) => { setDiff(null); setSelected(id); setTab("timeline"); }} />}
        {loaded && tab === "money" && (
          <div className="page-col">
            <MoneyPanel key={ingestRun} findings={findings} onShowFinding={(f) => { setFocusFinding(f.fingerprint); setTab("findings"); }} />
          </div>
        )}
        {loaded && tab === "clocks" && <ClockPanel devices={devices} anchors={anchors} onReviewed={async (d) => { await refresh(); if (d) setDiff(d); }} />}
        {loaded && tab === "export" && (
          <div className="page-col">
            <ExportPanel key={ingestRun} caseId={CASE} />
          </div>
        )}
        {loaded && tab === "ledger" && (
          <div className="page-col">
            <LedgerPanel key={ingestRun} devices={devices} onChanged={(sk) => { setSkipped(sk); refresh(); }} />
          </div>
        )}
      </main>
      {uploading && <UploadDialog limits={health?.upload ?? null} onClose={() => setUploading(false)} onDone={onUploaded} />}
      {gloss && <Glossary onClose={() => setGloss(false)} />}
    </div>
  );
}
