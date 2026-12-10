"""Concurrent API requests share one SQLite connection; none may fail or fork the ledger."""
import threading
from collections import Counter
from pathlib import Path

from fastapi.testclient import TestClient

from samay import custody
from samay.api import main
from samay.db import store
from samay.ingest import ingest_folder

CONTROL = Path(__file__).resolve().parents[2] / "data" / "case_CONTROL-01" / "exhibits"


def test_parallel_reviews_and_verifies_all_succeed_and_chain_holds():
    c = store.connect(":memory:")
    ingest_folder(c, CONTROL, case_id=main.DEMO_CASE)
    fids = [r[0] for r in c.execute("SELECT id FROM findings")]
    before = c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
    prev = main._conn
    main.set_connection(c)
    codes, errors = Counter(), []

    def worker(i: int) -> None:
        cl = TestClient(main.app, raise_server_exceptions=True)
        for k in range(10):
            try:
                r = cl.post("/api/review/finding", json={
                    "finding_id": fids[(i + k) % len(fids)], "action": "ACCEPT", "reviewer": f"t{i}"})
                codes[r.status_code] += 1
                cl.post("/api/ledger/verify", json={})
            except Exception as e:  # noqa: BLE001 - collected and asserted on below
                errors.append(f"{type(e).__name__}: {e}")

    try:
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        main.set_connection(prev)
    assert errors == [] and codes == Counter({200: 80})
    assert c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == before + 80
    v = custody.verify(c, rehash_files=False)
    assert v.ok, v.problem
