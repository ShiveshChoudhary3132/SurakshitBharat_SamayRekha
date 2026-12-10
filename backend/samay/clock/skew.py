"""Clock-skew solver: weighted least squares over the anchor-pair graph.

Unknowns: offset(d) = device clock reading - true time, for every untrusted device.
Trusted (server) clocks are fixed at 0. Each usable anchor gives one equation
    offset(a) - offset(b) = reading(a) - reading(b) - expected delay     weight 1/σ_rule²
where the expected delay is the midpoint of the rule's one-sided delay range (an SMS arrives
after the bank posts it), and 0 for rules without one.

A device gets an offset only if it has >= 2 usable anchors AND is connected to a trusted
clock through solved devices. Otherwise its offset is INSUFFICIENT_DATA: stored as NULL,
never assumed to be zero, and its events are widened instead (see apply()).

σ reported = sqrt(statistical + shared):
  statistical = diag((AᵀWA)⁻¹), inflated by sqrt(χ²/dof) when the fit is worse than claimed;
  shared      = what an error in a rule's *assumed typical delay* does to the offsets. That
                error is common to every anchor of the rule, so it does not average away with
                more anchors; it is propagated with the sandwich formula
                (AᵀWA)⁻¹ AᵀW (Σ_r σ_r² s_r s_rᵀ) WA (AᵀWA)⁻¹, s_r = the rule's lag signs.
One pass of outlier rejection drops anchors whose residual exceeds 4σ_rule.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict

import numpy as np

from samay.adapters import trusted_device_labels
from samay.clock import modelcheck
from samay.clock.anchors import RULES
from samay.db import store
from samay.intervals import HOUR
from samay.model import Finding

MIN_ANCHORS = 2
OUTLIER_K = 4.0
# Unknown-skew widening for devices the solver could not anchor. A consumer RTC left unset
# can be off by minutes to hours; 1 h is a stated, adjustable assumption, not a measurement.
UNSOLVED_WIDEN_MS = 1 * HOUR
VERSION = "0.2.0"


def _load(conn, case_id):
    rows = conn.execute(
        """SELECT a.id, a.match_rule, a.event_a, a.event_b,
                  da.label AS dev_a, db.label AS dev_b, ea.kind AS kind_a, eb.kind AS kind_b,
                  json_extract(ea.payload_json, '$.reading_ms') AS ra,
                  json_extract(eb.payload_json, '$.reading_ms') AS rb
           FROM anchors a JOIN events ea ON ea.id = a.event_a JOIN events eb ON eb.id = a.event_b
           JOIN devices da ON da.id = ea.device_id JOIN devices db ON db.id = eb.device_id
           WHERE ea.case_id = ?""", (case_id,)).fetchall()
    out = []
    for r in rows:
        if "|REFUSED" in r["match_rule"]:
            continue
        rule = RULES[r["match_rule"]]
        sign = rule.lag_sign(r["kind_a"], r["kind_b"])
        out.append(dict(r, measured=r["ra"] - r["rb"] - sign * rule.lag_mean_ms, sigma=rule.sigma_ms,
                        lag_sign=sign, shared_sigma=rule.lag_sigma_ms if sign else 0.0))
    return out


def _fix(anchors, manual: dict[str, tuple[float, float]]):
    """Fold reviewer-set offsets into the anchors: a device with a manual offset is known, like a
    reference clock but at its own offset, so its term moves to the measured side and its
    uncertainty is added to the anchor's."""
    out = []
    for a in anchors:
        a = dict(a)
        for side, sign in (("dev_a", -1), ("dev_b", 1)):
            if a[side] in manual:
                off, sig = manual[a[side]]
                a["measured"] += sign * off
                a["sigma"] = math.hypot(a["sigma"], sig)
        out.append(a)
    return out


def _fit(anchors, known):
    """Weighted least squares with one pass of outlier rejection.
    Returns (used anchors, solved devices, anchor counts, {device: (offset, σ)}, dropped)."""
    used, unknowns, counts = _solvable(anchors, known)
    result, dropped = {}, []
    if used and unknowns:
        result, resid, _chi2, _dof = _solve(used, unknowns)
        bad = [a for a, r in zip(used, resid) if abs(r) > OUTLIER_K * a["sigma"]]
        if bad:
            dropped = bad
            used, unknowns, counts = _solvable([a for a in used if a not in bad], known)
            result = _solve(used, unknowns)[0] if used and unknowns else {}
    return used, unknowns, counts, result, dropped


def _solvable(anchors, trusted):
    """Iteratively drop devices with < MIN_ANCHORS or no path to a trusted clock."""
    active = list(anchors)
    while True:
        count = defaultdict(int)
        for a in active:
            for d in (a["dev_a"], a["dev_b"]):
                if d not in trusted:
                    count[d] += 1
        weak = {d for d, n in count.items() if n < MIN_ANCHORS}
        # connectivity to trusted
        adj = defaultdict(set)
        for a in active:
            if a["dev_a"] not in weak and a["dev_b"] not in weak:
                adj[a["dev_a"]].add(a["dev_b"])
                adj[a["dev_b"]].add(a["dev_a"])
        reach, stack = set(), [d for d in trusted if d in adj]
        while stack:
            d = stack.pop()
            if d in reach:
                continue
            reach.add(d)
            stack.extend(adj[d] - reach)
        keep = [a for a in active if a["dev_a"] in reach and a["dev_b"] in reach]
        if len(keep) == len(active):
            return keep, {d for d in reach if d not in trusted}, dict(count)
        active = keep


def _solve(anchors, unknowns):
    idx = {d: i for i, d in enumerate(sorted(unknowns))}
    A = np.zeros((len(anchors), len(idx)))
    y = np.zeros(len(anchors))
    w = np.zeros(len(anchors))
    for k, a in enumerate(anchors):
        if a["dev_a"] in idx:
            A[k, idx[a["dev_a"]]] += 1
        if a["dev_b"] in idx:
            A[k, idx[a["dev_b"]]] -= 1
        y[k], w[k] = a["measured"], 1.0 / a["sigma"]
    Aw, yw = A * w[:, None], y * w
    x, *_ = np.linalg.lstsq(Aw, yw, rcond=None)
    resid = y - A @ x
    dof = max(1, len(anchors) - len(idx))
    chi2 = float(np.sum((resid * w) ** 2))
    cov = np.linalg.pinv(Aw.T @ Aw)
    scale = max(1.0, math.sqrt(chi2 / dof))
    shared = np.zeros(len(idx))
    for rule in {a["match_rule"] for a in anchors}:
        s_r = np.array([a["lag_sign"] if a["match_rule"] == rule else 0 for a in anchors], dtype=float)
        sd = next(a["shared_sigma"] for a in anchors if a["match_rule"] == rule)
        if sd and s_r.any():
            v = cov @ (A.T @ (w ** 2 * s_r))
            shared += (v * sd) ** 2
    sig = np.sqrt(np.clip(np.diag(cov), 0, None) * scale ** 2 + shared)
    return ({d: (float(x[i]), float(sig[i])) for d, i in idx.items()}, resid, chi2, dof)


def solve(conn, case_id: str) -> dict:
    from samay.review import manual_offsets
    trusted = trusted_device_labels(conn, case_id)
    manual_entries = {d: e for d, e in manual_offsets(conn, case_id).items() if d not in trusted}
    manual = {d: (float(e["offset_ms"]), float(e["sigma_ms"])) for d, e in manual_entries.items()}
    raw_anchors = _load(conn, case_id)
    anchors = _fix(raw_anchors, manual)
    known = trusted | set(manual)  # fixed clocks: references at 0, manual ones at their own offset
    # A hand-entered offset is screened before it can move anything else: fit the other anchors
    # first, then keep only the manual device's pairs that agree with its entry within 4σ. A wrong
    # entry then affects that device alone, and its disagreeing pairs are reported, not hidden.
    contested = []
    if manual:
        first = _fit([a for a in anchors if not ({a["dev_a"], a["dev_b"]} & set(manual))], known)[3]
        for a in anchors:
            if not ({a["dev_a"], a["dev_b"]} & set(manual)):
                continue
            oa = 0.0 if a["dev_a"] in known else first.get(a["dev_a"], (None,))[0]
            ob = 0.0 if a["dev_b"] in known else first.get(a["dev_b"], (None,))[0]
            if oa is not None and ob is not None and abs(r := a["measured"] - (oa - ob)) > OUTLIER_K * a["sigma"]:
                contested.append((a, round(r)))
    contested_ids = {a["id"] for a, _ in contested}
    used, unknowns, counts, result, dropped = _fit([a for a in anchors if a["id"] not in contested_ids], known)

    used_ids = {a["id"] for a in used}
    all_devices = [r["label"] for r in conn.execute("SELECT label FROM devices WHERE case_id = ?", (case_id,))]
    report = {"step": "skew", "trusted": sorted(trusted), "devices": {}}
    with conn:
        for a in anchors:  # measured here already has any manual offset folded in
            oa = 0.0 if a["dev_a"] in known else result.get(a["dev_a"], (None,))[0]
            ob = 0.0 if a["dev_b"] in known else result.get(a["dev_b"], (None,))[0]
            residual = None if oa is None or ob is None else round(a["measured"] - (oa - ob))
            conn.execute("UPDATE anchors SET residual_ms=?, used_in_solve=? WHERE id=?",
                         (residual, int(a["id"] in used_ids), a["id"]))
        for label in all_devices:
            direct = sum(1 for a in used if label in (a["dev_a"], a["dev_b"]))
            if label in trusted:
                vals = (0, 0, direct, "REFERENCE: server clock, offset fixed at 0")
            elif label in manual:
                e = manual_entries[label]
                vals = (int(e["offset_ms"]), int(e["sigma_ms"]), direct,
                        f"MANUAL: set by {e['reviewer']} (ledger #{e['ledger_id']}): {e.get('text', '')}")
            elif label in result:
                off, sig = result[label]
                vals = (round(off), max(1, round(sig)), direct,
                        f"WLS v{VERSION}: {direct} anchors, vs {', '.join(sorted(trusted))}")
            else:
                n = counts.get(label, 0)
                vals = (None, None, n, f"INSUFFICIENT_DATA: {n} usable anchor(s), need "
                        f">= {MIN_ANCHORS} and a path to a trusted clock")
            conn.execute("UPDATE devices SET clock_offset_ms=?, clock_sigma_ms=?, anchor_count=?,"
                         " method=? WHERE case_id=? AND label=?", (*vals, case_id, label))
            report["devices"][label] = {"offset_ms": vals[0], "sigma_ms": vals[1],
                                        "anchors": vals[2], "method": vals[3]}

    for label, d in report["devices"].items():
        if d["offset_ms"] is None:
            refs = [r[0] for r in conn.execute(
                "SELECT e.source_ref_id FROM events e JOIN devices v ON v.id = e.device_id"
                " WHERE v.label = ? AND e.case_id = ? ORDER BY e.id LIMIT 5", (label, case_id))]
            if refs:
                store.store_finding(conn, Finding(
                    case_id=case_id, rule_id="clock.insufficient_anchors", module="clock",
                    title=f"Clock offset for '{label}' cannot be determined",
                    status="INSUFFICIENT_DATA", source_ref_ids=tuple(refs),
                    detail=d["method"] + ". Offset is reported as unknown, not zero; this "
                           f"device's times are widened by ±{UNSOLVED_WIDEN_MS // 60000} min.",
                    basis={"min_anchors": MIN_ANCHORS, "anchors": d["anchors"]}))
    report["manual_checks"] = _manual_checks(conn, case_id, anchors, manual, contested)
    report["model_checks"] = _model_checks(conn, case_id, used, result, trusted, manual)
    report["outliers_dropped"] = [a["id"] for a in dropped]
    return report


def _fmt_s(ms: float) -> str:
    return f"{ms / 1000:+.1f} s"


def _manual_checks(conn, case_id: str, anchors: list[dict], manual: dict, contested: list) -> dict:
    """A hand-entered offset is checked against the device's own anchors, never silently trusted
    over them: where they disagree by more than 4σ, a REVIEW finding cites the pairs."""
    out = {}
    for label, (off, sig) in manual.items():
        rows = [a for a in anchors if label in (a["dev_a"], a["dev_b"])]
        bad = [(a, r) for a, r in contested if label in (a["dev_a"], a["dev_b"])]
        out[label] = {"anchors": len(rows), "disagree": len(bad)}
        if not bad:
            continue
        ev_ids = tuple(dict.fromkeys(e for a, _ in bad for e in (a["event_a"], a["event_b"])))
        refs = tuple(x[0] for x in conn.execute(
            f"SELECT source_ref_id FROM events WHERE id IN ({','.join('?' * len(ev_ids))})", ev_ids))
        worst = max(bad, key=lambda x: abs(x[1]))[1]
        store.store_finding(conn, Finding(
            case_id=case_id, rule_id="CLK-MANUAL", module="clock", status="REVIEW", severity="medium",
            title=f"Manual clock offset for '{label}' disagrees with {len(bad)} of its {len(rows)} anchor(s)",
            detail=(f"The offset entered by hand, {_fmt_s(off)} ± {sig / 1000:.1f} s, is used for the timeline. "
                    f"{len(bad)} anchor pair(s) on this device measure something else, by up to "
                    f"{abs(worst) / 1000:.1f} s (more than {OUTLIER_K:g}σ). Either the entry or those matches is wrong."),
            source_ref_ids=refs, event_ids=ev_ids,
            basis={"device": label, "offset_ms": off, "sigma_ms": sig, "worst_residual_ms": worst}))
    return out


def _model_checks(conn, case_id: str, used: list[dict], result: dict, trusted: set[str],
                  manual: dict | None = None) -> dict:
    """Test the constant-offset assumption per solved device (see modelcheck.py). REVIEW only.
    The anchors' measured values already have manual offsets folded in, so a manual device's
    side reads 0 here, like a reference clock's."""
    out = {}
    fixed = trusted | set(manual or {})
    for label in sorted(result):
        mc = modelcheck.check(label, used, result, fixed)
        out[label] = {k: v for k, v in mc.items() if k != "rows"}
        ev_ids = tuple(dict.fromkeys(e for r in mc["rows"] for e in (r["anchor"]["event_a"], r["anchor"]["event_b"])))
        if not ev_ids:
            continue
        refs = tuple(x[0] for x in conn.execute(
            f"SELECT source_ref_id FROM events WHERE id IN ({','.join('?' * len(ev_ids))})", ev_ids))
        off, sig = result[label]
        d, st, z = mc["drift"], mc["step"], mc["zone"]
        alt = {"step": " A single clock reset fits too, less well.",
               "drift": " A steady drift fits too, less well."}.get(mc["alternative"] or "", "")
        if mc["best"] == "drift":
            store.store_finding(conn, Finding(
                case_id=case_id, rule_id="CLK-DRIFT", module="clock", status="REVIEW", severity="medium",
                title=f"Clock of '{label}' appears to drift ({d['rate_ppm']:+.0f} ppm)",
                detail=(f"Across {d['n']} anchors over {d['span_h']:.1f} h, a drifting clock (offset changing by "
                        f"{d['drift_over_span_ms'] / 1000:.1f} s over the span) fits clearly better than one constant "
                        f"offset (BIC gain {d['bic_gain']:.1f} > {modelcheck.BIC_MARGIN:g}). The timeline still uses the "
                        f"constant offset {_fmt_s(off)}; times far from the anchors may be off by more than its σ.{alt}"),
                source_ref_ids=refs, event_ids=ev_ids, basis={"device": label, **d}))
        if mc["best"] == "step":
            store.store_finding(conn, Finding(
                case_id=case_id, rule_id="CLK-STEP", module="clock", status="REVIEW", severity="medium",
                title=f"Clock of '{label}' may have been reset (jump {_fmt_s(st['jump_ms'])})",
                detail=(f"The anchors fit two different constant offsets, {_fmt_s(st['before_ms'])} up to anchor "
                        f"#{st['split_after_anchor']} and {_fmt_s(st['after_ms'])} after it, clearly better than one "
                        f"(BIC gain {st['bic_gain']:.1f}). A manual clock change, network time sync or battery pull "
                        f"can do this. The timeline still uses one offset; check events near the jump.{alt}"),
                source_ref_ids=refs, event_ids=ev_ids, basis={"device": label, **st}))
        inf = mc["influence"]
        if inf and inf["flag"]:
            store.store_finding(conn, Finding(
                case_id=case_id, rule_id="CLK-INFL", module="clock", status="REVIEW", severity="medium",
                title=f"Offset of '{label}' rests on one anchor the others disagree with (anchor #{inf['anchor']})",
                detail=(f"Without anchor #{inf['anchor']} the offset would be {_fmt_s(inf['offset_without_it_ms'])} "
                        f"instead of {_fmt_s(off)} ({inf['shift_ms'] / 1000:+.1f} s), and that anchor sits "
                        f"{inf['z']:.1f} σ from what the other {inf['n'] - 1} anchors say. Check that pair in "
                        f"Clocks & anchors: a wrong match, or a delay the rule does not allow for, would explain it. "
                        f"Weighted median of all anchors: {_fmt_s(inf['weighted_median_ms'])}."),
                source_ref_ids=refs, event_ids=ev_ids, basis={"device": label, **inf}))
        if z and z["flag"]:
            store.store_finding(conn, Finding(
                case_id=case_id, rule_id="CLK-TZ", module="clock", status="REVIEW", severity="medium",
                title=f"Offset of '{label}' is a whole number of quarter-hours ({z['quarter_hours'] * 15:+d} min)",
                detail=(f"The solved offset {_fmt_s(off)} ± {sig / 1000:.1f} s is within "
                        f"{z['tolerance_ms'] / 1000:.0f} s of {z['quarter_hours'] * 15:+d} min. That pattern fits a "
                        "clock set to another time zone (or with the zone set wrongly) better than ordinary drift. "
                        "The correction is applied either way; the zone explanation needs confirming on the device."),
                source_ref_ids=refs, event_ids=ev_ids, basis={"device": label, "offset_ms": off, **z}))
    return out


def apply(conn, case_id: str) -> dict:
    """Re-express each event on its device's corrected clock; record every change."""
    devices = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM devices WHERE case_id = ?", (case_id,))}
    trusted = trusted_device_labels(conn, case_id)
    moved = widened = 0
    ts = store.utcnow_iso()
    with conn:
        for e in conn.execute("SELECT id, device_id, utc_lower, utc_upper, payload_json FROM events"
                              " WHERE case_id = ?", (case_id,)).fetchall():
            dev = devices.get(e["device_id"])
            if dev is None or dev["label"] in trusted:
                continue
            p = json.loads(e["payload_json"])
            before = {"utc_lower": e["utc_lower"], "utc_upper": e["utc_upper"]}
            if dev["clock_offset_ms"] is not None:
                off, sig = dev["clock_offset_ms"], dev["clock_sigma_ms"]
                half = p.get("resolution_ms", 1000) // 2 if p.get("resolution_ms", 0) > 1000 else 0
                centre = p["reading_ms"] - off
                lo, hi = centre - half - 2 * sig, centre + half + 2 * sig
                op = "SKEW_CORRECT"
                sign = "+" if off >= 0 else "−"
                reason = (f"{dev['label']} clock {sign}{abs(off) / 1000:.1f} s ± {sig / 1000:.1f} s "
                          f"({dev['anchor_count']} anchors) removed; interval = reading ± "
                          f"resolution/2 ± 2σ. Zone assumption and clock error are measured "
                          f"together against the trusted clock.")
                moved += 1
            else:
                lo, hi = e["utc_lower"] - UNSOLVED_WIDEN_MS, e["utc_upper"] + UNSOLVED_WIDEN_MS
                op = "SKEW_UNKNOWN_WIDEN"
                reason = (f"{dev['label']} clock offset unknown (INSUFFICIENT_DATA); widened by "
                          f"±{UNSOLVED_WIDEN_MS // 60000} min, not assumed to be zero")
                widened += 1
            after = {"utc_lower": lo, "utc_upper": hi}
            p["clock_correction"] = reason
            conn.execute("UPDATE events SET utc_lower=?, utc_upper=?, payload_json=? WHERE id=?",
                         (lo, hi, json.dumps(p, ensure_ascii=False, sort_keys=True), e["id"]))
            conn.execute("INSERT INTO transforms(event_id, op, before, after, reason, ts, actor)"
                         " VALUES (?,?,?,?,?,?,?)", (e["id"], op, json.dumps(before),
                                                     json.dumps(after), reason, ts,
                                                     f"system:skew v{VERSION}"))
    return {"step": "apply_skew", "moved": moved, "widened": widened}
