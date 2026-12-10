"""Does a constant clock offset actually explain a device's anchors?

The solver assumes each device clock is off by one constant amount. Real clocks also drift
(a rate error, ppm) or jump (someone sets the clock, an NTP sync, a battery pull), and a clock
set to the wrong time zone shows an offset of whole quarter-hours. Willassen (2008) frames this
as testing clock hypotheses against the evidence; Paxson (1998) and Buchholz & Tjaden (2007)
show adjustments and skew are common in practice; Vanini et al. (2024) separate time anchors
from time anomalies. These checks test the constant model; they never replace it.

Per solved device, each anchor gives one offset reading o_k (its measured difference with the
other side's offset removed), at device time t_k, with σ_k. Then:

  drift   o = a + b·(t - t̄) beats o = a  by  Δχ² - ln n > 6 (BIC, one extra parameter),
          n >= 4, and the drift over the span exceeds 2× the median σ.
  step    o = a₁ before a split, a₂ after (>= 2 anchors each side)  by  Δχ² - 2·ln n > 6
          (the split position counts as a parameter too), and |a₂ - a₁| > 2× median σ.
  zone    |offset| >= 15 min and within max(60 s, 2σ) of a whole multiple of 15 min.

Each is a REVIEW finding citing the anchors. The constant-offset solution stays in place;
a person decides whether the clock drifted, jumped, or was set to another zone.
"""
from __future__ import annotations

import math
from statistics import median

import numpy as np

QUARTER_HOUR_MS = 15 * 60_000
BIC_MARGIN = 6.0
MIN_DRIFT_ANCHORS = 4
Z_OUTLIER = 3.5


def offset_readings(device: str, anchors: list[dict], offsets: dict[str, float], trusted: set[str]) -> list[dict]:
    """One offset estimate per anchor touching `device`, from the other side's solved offset."""
    out = []
    for a in anchors:
        if device == a["dev_a"]:
            other, sign, t = a["dev_b"], 1, a["ra"]
        elif device == a["dev_b"]:
            other, sign, t = a["dev_a"], -1, a["rb"]
        else:
            continue
        o_other = 0.0 if other in trusted else offsets.get(other)
        if o_other is None or t is None:
            continue
        # measured = off(a) - off(b)
        o = a["measured"] + o_other if sign == 1 else o_other - a["measured"]
        out.append({"anchor": a, "t": float(t), "o": float(o), "s": float(a["sigma"])})
    return sorted(out, key=lambda r: (r["t"], r["anchor"]["id"]))


def _chi2_const(o, w):
    m = float(np.sum(w * o) / np.sum(w))
    return float(np.sum(w * (o - m) ** 2)), m


def drift(rows: list[dict]) -> dict | None:
    n = len(rows)
    if n < MIN_DRIFT_ANCHORS:
        return None
    t = np.array([r["t"] for r in rows])
    o = np.array([r["o"] for r in rows])
    w = 1.0 / np.array([r["s"] for r in rows]) ** 2
    if t.max() - t.min() <= 0:
        return None
    c0, _ = _chi2_const(o, w)
    tc = t - float(np.sum(w * t) / np.sum(w))
    b = float(np.sum(w * tc * o) / np.sum(w * tc ** 2))
    a = float(np.sum(w * (o - b * tc)) / np.sum(w))
    c1 = float(np.sum(w * (o - a - b * tc) ** 2))
    span = float(t.max() - t.min())
    gain = (c0 - c1) - math.log(n)
    drift_over_span = abs(b) * span
    med = median(r["s"] for r in rows)
    return {"rate_ppm": b * 1e6, "span_h": span / 3_600_000, "drift_over_span_ms": drift_over_span,
            "bic_gain": gain, "n": n, "median_sigma_ms": med, "chi2": c1, "chi2_constant": c0,
            "flag": gain > BIC_MARGIN and drift_over_span > 2 * med}


def step(rows: list[dict]) -> dict | None:
    n = len(rows)
    if n < 4:
        return None
    o = np.array([r["o"] for r in rows])
    w = 1.0 / np.array([r["s"] for r in rows]) ** 2
    c0, _ = _chi2_const(o, w)
    best = None
    for k in range(2, n - 1):
        if rows[k]["t"] == rows[k - 1]["t"]:
            continue
        cl, ml = _chi2_const(o[:k], w[:k])
        cr, mr = _chi2_const(o[k:], w[k:])
        if best is None or cl + cr < best[0]:
            best = (cl + cr, k, ml, mr)
    if best is None:
        return None
    c1, k, ml, mr = best
    gain = (c0 - c1) - 2 * math.log(n)
    med = median(r["s"] for r in rows)
    return {"split_after_anchor": rows[k - 1]["anchor"]["id"], "before_ms": ml, "after_ms": mr,
            "jump_ms": mr - ml, "bic_gain": gain, "n": n, "median_sigma_ms": med, "chi2": c1,
            "flag": gain > BIC_MARGIN and abs(mr - ml) > 2 * med}


def weighted_median(vals: list[float], weights: list[float]) -> float:
    pairs = sorted(zip(vals, weights))
    half, acc = sum(weights) / 2, 0.0
    for v, w in pairs:
        acc += w
        if acc >= half:
            return v
    return pairs[-1][0]


def influence(rows: list[dict]) -> dict | None:
    """Leave-one-out (jackknife) check. For each anchor: the offset from all the *other* anchors,
    and how far this anchor sits from it in its own combined σ (z). Flag an anchor that both
    moves the solved offset by more than 2σ and disagrees with the rest (z > 3.5): the answer
    then rests on one anchor the others contradict. A dominant but agreeing anchor (one precise
    SMS among coarse call-log pairs) is normal and not flagged. The weighted median is reported
    beside the weighted mean as a robust cross-check."""
    n = len(rows)
    if n < 3:
        return None
    w = [1 / r["s"] ** 2 for r in rows]
    sw = sum(w)
    mean = sum(r["o"] * x for r, x in zip(rows, w)) / sw
    sig = sw ** -0.5
    worst = None
    for r, x in zip(rows, w):
        rest = sw - x
        m = (mean * sw - r["o"] * x) / rest
        z = abs(r["o"] - m) / math.sqrt(r["s"] ** 2 + 1 / rest)
        cand = (abs(m - mean) > 2 * sig and z > Z_OUTLIER, z, r["anchor"]["id"], m)
        if worst is None or cand[:2] > worst[:2]:
            worst = cand
    flag, z, aid, m = worst
    return {"n": n, "offset_ms": mean, "sigma_ms": sig,
            "weighted_median_ms": weighted_median([r["o"] for r in rows], w),
            "anchor": aid, "z": z, "offset_without_it_ms": m, "shift_ms": m - mean, "flag": flag}


def choose(d: dict | None, st: dict | None) -> tuple[str | None, str | None]:
    """When both drift and step beat a constant offset, report the one with the lower BIC and
    name the other as an alternative; a slow drift and a jump can look alike over few anchors.
    BIC = χ² + k·ln n, k = 2 (offset, rate) or 3 (two offsets, split)."""
    cands = []
    if d and d["flag"]:
        cands.append(("drift", d["chi2"] + 2 * math.log(d["n"])))
    if st and st["flag"]:
        cands.append(("step", st["chi2"] + 3 * math.log(st["n"])))
    if not cands:
        return None, None
    cands.sort(key=lambda x: x[1])
    return cands[0][0], (cands[1][0] if len(cands) > 1 else None)


def explain(rows: list[dict]) -> dict:
    """One explanation per device, chosen by BIC among those that pass their own gate:
        drift        χ²(offset + rate)          + 2·ln n
        step         χ²(two offsets)            + 3·ln n
        bad anchor   χ²(constant, without it)   + 2·ln n   (its own offset is a free parameter)
    The lowest wins; the runner-up is named as an alternative. A drifting clock also makes its
    end anchors disagree, and one wrong anchor can mimic a jump, so they are weighed against
    each other rather than all reported."""
    d, st, inf = drift(rows), step(rows), influence(rows)
    n = len(rows)
    cands = []
    if d and d["flag"]:
        cands.append(("drift", d["chi2"] + 2 * math.log(n)))
    if st and st["flag"]:
        cands.append(("step", st["chi2"] + 3 * math.log(n)))
    if inf and inf["flag"]:
        rest = [r for r in rows if r["anchor"]["id"] != inf["anchor"]]
        o = np.array([r["o"] for r in rest])
        w = 1.0 / np.array([r["s"] for r in rest]) ** 2
        cands.append(("bad_anchor", _chi2_const(o, w)[0] + 2 * math.log(n)))
    cands.sort(key=lambda x: x[1])
    best = cands[0][0] if cands else None
    alt = cands[1][0] if len(cands) > 1 else None
    if inf and inf["flag"] and best != "bad_anchor":
        inf = {**inf, "flag": False, "withdrawn": f"{best} explains the anchors better"}
    return {"drift": d, "step": st, "influence": inf,
            "best": best if best != "bad_anchor" else None, "alternative": alt if alt != "bad_anchor" else None}


def zone_shaped(offset_ms: float, sigma_ms: float) -> dict | None:
    if abs(offset_ms) < QUARTER_HOUR_MS:
        return None
    q = round(offset_ms / QUARTER_HOUR_MS)
    rest = offset_ms - q * QUARTER_HOUR_MS
    tol = max(60_000.0, 2 * sigma_ms)
    return {"quarter_hours": q, "zone_part_ms": q * QUARTER_HOUR_MS, "remaining_ms": rest,
            "tolerance_ms": tol, "flag": abs(rest) <= tol}


def check(device: str, anchors: list[dict], offsets: dict[str, tuple[float, float]],
          trusted: set[str]) -> dict:
    off_only = {d: v[0] for d, v in offsets.items()}
    rows = offset_readings(device, anchors, off_only, trusted)
    o, s = offsets[device]
    return {"anchors": [r["anchor"]["id"] for r in rows], **explain(rows), "zone": zone_shaped(o, s), "rows": rows}
