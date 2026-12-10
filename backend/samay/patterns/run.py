"""Pipeline step: every pattern rule in turn. A rule that fails is reported, never fatal."""
from __future__ import annotations

from samay.patterns import common

def run(conn, case_id: str) -> dict:
    from samay.patterns import breaks, crosscase, network, phrases, routines, sequences  # noqa: F401 (register)
    evs, ids = common.load(conn, case_id)
    out = {"step": "patterns", "events": len(evs), "identity_links": len(ids.links), "found": {}, "errors": {}}
    for name, fn in common.RULES:
        try:
            out["found"][name] = fn(conn, case_id, evs, ids)
        except Exception as e:  # noqa: BLE001 - one broken rule must not stop the case
            out["errors"][name] = f"{type(e).__name__}: {e}"
    return out
