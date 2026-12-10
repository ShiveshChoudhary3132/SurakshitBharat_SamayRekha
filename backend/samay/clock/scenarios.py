"""Seeded clock-fault scenarios: score the clock-model checks against known faults.

No public ground-truth set exists for timeline tools (Breitinger, Studiawan & Hargreaves, SoK,
DFRWS USA 2025), so this one is generated. Each scenario is one device's anchor offsets with a
known cause, drawn with a fixed seed:

  constant   offset + noise                                   expect: no flag
  drift      offset + rate·t + noise (rate 10-200 ppm)        expect: CLK-DRIFT if detectable
  step       offset, then offset + jump after a split         expect: CLK-STEP  if detectable
  zone       k·15 min + small skew (|skew| < 45 s)            expect: CLK-TZ
  bad_anchor constant, but the most precise anchor is a wrong
             match (off by 30-300 s)                          expect: CLK-INFL naming that anchor

"Detectable" is stated in advance, not tuned on the result: the fault's size over the anchors
must exceed 4× the median anchor σ. A fault smaller than the noise is not expected to be seen,
and missing it is not counted as a miss.

Noise is Gaussian with each anchor's σ (one of the real rule σs). Anchor times are spread over
2-48 h. All of it is plain Python + modelcheck; no files, no database.
"""
from __future__ import annotations

import random
from statistics import median

from samay.clock import modelcheck

SEED = 20261208
PER_KIND = 200
SIGMAS = (408.0, 2000.0, 17400.0)  # SMS/mtime, DVR/photo, call-log rules
HOUR = 3_600_000


def _times(rng: random.Random, n: int) -> list[float]:
    span = rng.uniform(2, 48) * HOUR
    return sorted(rng.uniform(0, span) for _ in range(n))


def scenario(rng: random.Random, kind: str) -> dict:
    n = rng.randint(4, 20)
    ts = _times(rng, n)
    sig = [rng.choice(SIGMAS) for _ in range(n)]
    base = rng.uniform(-900_000, 900_000)
    while abs(base) >= modelcheck.QUARTER_HOUR_MS - 120_000 and kind != "zone":
        base = rng.uniform(-900_000, 900_000)  # keep non-zone cases off a quarter-hour
    truth, size = {}, 0.0
    if kind == "drift":
        rate = rng.uniform(10, 200) * 1e-6 * rng.choice((-1, 1))
        o = [base + rate * (t - ts[0]) for t in ts]
        size = abs(rate) * (ts[-1] - ts[0])
        truth = {"rate_ppm": rate * 1e6}
    elif kind == "step":
        k = rng.randint(2, n - 2) if n >= 4 else 2
        jump = rng.uniform(10_000, 300_000) * rng.choice((-1, 1))
        o = [base + (jump if i >= k else 0.0) for i in range(n)]
        size = abs(jump)
        truth = {"jump_ms": jump, "split": k}
    elif kind == "zone":
        q = rng.choice([q for q in range(-48, 57) if q not in (0,)])  # UTC-12 .. UTC+14 in quarter-hours
        skew = rng.uniform(-45_000, 45_000)
        base = q * modelcheck.QUARTER_HOUR_MS + skew
        o = [base] * n
        size = abs(base)
        truth = {"quarter_hours": q, "skew_ms": skew}
    else:
        o = [base] * n
    rows = [{"anchor": {"id": i + 1}, "t": t, "o": v + rng.gauss(0, s), "s": s}
            for i, (t, v, s) in enumerate(zip(ts, o, sig))]
    if kind == "bad_anchor":  # the most precise anchor is a wrong match, off by 30-300 s
        k = min(range(n), key=lambda i: (rows[i]["s"], i))
        err = rng.uniform(30_000, 300_000) * rng.choice((-1, 1))
        rows[k]["o"] += err
        size = abs(err)
        truth = {"bad_anchor": rows[k]["anchor"]["id"], "error_ms": err}
    med = median(sig)
    detectable = {"constant": False, "drift": size > 4 * med and n >= modelcheck.MIN_DRIFT_ANCHORS,
                  "step": size > 4 * med, "zone": True,
                  # needs enough other weight to outvote the wrong anchor
                  "bad_anchor": n >= 4 and size > 4 * med}[kind]
    return {"kind": kind, "rows": rows, "n": n, "median_sigma": med, "detectable": detectable, **truth}


def judge(sc: dict) -> dict:
    rows = sc["rows"]
    w = [1 / r["s"] ** 2 for r in rows]
    off = sum(r["o"] * x for r, x in zip(rows, w)) / sum(w)
    sig = sum(w) ** -0.5
    e, z = modelcheck.explain(rows), modelcheck.zone_shaped(off, sig)
    inf = e["influence"]
    flags = ({e["best"]} if e["best"] else set()) | ({"zone"} if z and z["flag"] else set())
    if inf and inf["flag"]:
        flags.add("bad_anchor" if inf["anchor"] == sc.get("bad_anchor") else "wrong_anchor_named")
    return {"flags": flags, "offset_ms": off}


def run(seed: int = SEED, per_kind: int = PER_KIND) -> dict:
    rng = random.Random(seed)
    out = {}
    for kind in ("constant", "drift", "step", "zone", "bad_anchor"):
        tot = det = hit = other = alarms = 0
        for _ in range(per_kind):
            sc = scenario(rng, kind)
            flags = judge(sc)["flags"]
            tot += 1
            if kind == "constant":
                alarms += bool(flags)
                continue
            if not sc["detectable"]:
                continue
            det += 1
            hit += kind in flags
            other += bool(flags - {kind})
        out[kind] = {"scenarios": tot, "detectable": det, "found": hit, "also_flagged_other": other,
                     "recall_pct": None if det == 0 else 100.0 * hit / det,
                     **({"false_alarms": alarms, "false_alarm_pct": 100.0 * alarms / tot} if kind == "constant" else {})}
    return {"seed": seed, "per_kind": per_kind, "kinds": out}
