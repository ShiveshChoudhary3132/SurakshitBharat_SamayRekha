"""Evidence Merkle tree (RFC 9162 s.2.1) in the export, and single-exhibit inclusion proofs."""
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from samay.db import store
from samay.ingest import ingest_folder
from samay.sakshya import verify_ledger as vl

DEMO = Path(__file__).resolve().parents[2] / "data" / "case_DEMO-01" / "exhibits"
H = lambda b: hashlib.sha256(b).digest()  # noqa: E731


def _leaves(n):
    return [vl.leaf_hash(bytes([i])) for i in range(n)]


def test_tree_shape_matches_rfc_9162():
    l = _leaves(3)
    assert vl.tree_root([]) == H(b"")
    assert vl.leaf_hash(b"x") == H(b"\x00x") and vl.node_hash(b"a", b"b") == H(b"\x01ab")
    assert vl.tree_root(l) == vl.node_hash(vl.node_hash(l[0], l[1]), l[2])  # split at 2, not halves
    l5 = _leaves(5)
    assert vl.tree_root(l5) == vl.node_hash(vl.tree_root(l5[:4]), l5[4])


@pytest.mark.parametrize("n", range(1, 18))
def test_every_audit_path_verifies_and_only_for_its_own_leaf(n):
    l = _leaves(n)
    root = vl.tree_root(l)
    for m in range(n):
        p = vl.audit_path(m, l)
        assert vl.root_from_path(m, n, l[m], p) == root
        if n > 1:
            assert vl.root_from_path((m + 1) % n, n, l[m], p) != root      # wrong position
            assert vl.root_from_path(m, n, vl.leaf_hash(b"other"), p) != root
    assert vl.root_from_path(n, n, l[0], []) is None


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    from samay.sakshya import export
    tmp = tmp_path_factory.mktemp("m")
    c = store.connect(":memory:")
    ingest_folder(c, DEMO, case_id="E")
    out = export.build(c, "E", tmp, reviewer="IO")
    d = tmp / "x"
    zipfile.ZipFile(next(tmp.rglob("*.zip"))).extractall(d)
    return d


def _run(d, *a):
    return subprocess.run([sys.executable, str(d / "verify_ledger.py"), *a], cwd=d,
                          capture_output=True, text=True, encoding="utf-8")


def test_export_records_root_in_ledger_and_verifies(bundle):
    tree = json.loads((bundle / "evidence_tree.json").read_text(encoding="utf-8"))
    rows = [json.loads(x) for x in (bundle / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    exp = [r for r in rows if r["action"] == "EXPORT_CREATED"][-1]
    assert json.loads(exp["reason"])["evidence_root"] == tree["root"]
    distinct = {hashlib.sha256(p.read_bytes()).hexdigest() for p in DEMO.rglob("*") if p.is_file()}
    assert {lf["sha256"] for lf in tree["leaves"]} == distinct  # one leaf per distinct file (copies share one)
    r = _run(bundle)
    assert r.returncode == 0 and "inclusion proof" in r.stdout


def test_single_exhibit_proof_and_a_changed_copy(bundle, tmp_path):
    img = DEMO / "IMG_0401.jpg"
    ok = _run(bundle, "--exhibit", str(img))
    assert ok.returncode == 0 and "recorded in the ledger" in ok.stdout
    bad = tmp_path / "IMG_0401.jpg"
    bad.write_bytes(img.read_bytes() + b"\0")
    no = _run(bundle, "--exhibit", str(bad))
    assert no.returncode == 1 and "NOT AN EXHIBIT" in no.stdout


def test_exhibit_path_that_cannot_be_read_is_a_usage_error(bundle, tmp_path):
    """The exhibit is not inside the bundle; a wrong path must say so, not end in a traceback."""
    for path in ("IMG_0401.jpg", str(tmp_path)):  # not there; a folder
        r = _run(bundle, "--exhibit", path)
        assert r.returncode == 2 and "nothing was verified" in r.stdout and "Traceback" not in r.stderr


def test_tampered_tree_fails(bundle):
    tree = json.loads((bundle / "evidence_tree.json").read_text(encoding="utf-8"))
    tree["leaves"][0]["proof"][0] = "00" * 32
    assert vl.check_tree(tree, tree["root"]) and "does not lead" in vl.check_tree(tree, tree["root"])
    assert "differs" in vl.check_tree({**tree, "root": "ab" * 32}, tree["root"])


def test_tree_certifies_only_the_exported_case(tmp_path):
    # One database can hold several cases; an export must neither certify nor name another
    # case's files (the Section 63 checklist already covers only this case).
    import shutil

    from samay.sakshya import export
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    shutil.copy(DEMO / "call_log.csv", a)
    shutil.copy(DEMO / "agreement.pdf", b / "other_case.pdf")
    c = store.connect(":memory:")
    ingest_folder(c, a, case_id="A")
    ingest_folder(c, b, case_id="B")
    r = export.build(c, "A", tmp_path / "out", reviewer="IO")
    d = tmp_path / "x"
    zipfile.ZipFile(r["path"]).extractall(d)
    tree = json.loads((d / "evidence_tree.json").read_text(encoding="utf-8"))
    assert [lf["file"] for lf in tree["leaves"]] == ["call_log.csv"]
    assert _run(d).returncode == 0
    p = _run(d, "--exhibit", str(b / "other_case.pdf"))
    assert p.returncode == 1 and "NOT AN EXHIBIT" in p.stdout


def _drop_from_manifest(d, name):
    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    man["files"].pop(name)
    (d / "manifest.json").write_text(json.dumps(man), encoding="utf-8")


def _drop_tree(d):
    (d / "evidence_tree.json").unlink()
    _drop_from_manifest(d, "evidence_tree.json")
    return ()


def _drop_a_leaf(d):
    t = json.loads((d / "evidence_tree.json").read_text(encoding="utf-8"))
    t["leaves"].pop()
    (d / "evidence_tree.json").write_text(json.dumps(t), encoding="utf-8")
    _drop_from_manifest(d, "evidence_tree.json")
    return ()


def _array_line(d):
    led = d / "ledger.jsonl"
    led.write_text("[]\n" + led.read_text(encoding="utf-8"), encoding="utf-8")
    return ()


@pytest.mark.parametrize("attack", [
    _drop_tree,                                          # manifest.json is not in the ledger
    _drop_a_leaf,                                        # remaining proofs still verify
    _array_line,                                         # must fail with a reason, not a traceback
    lambda d: ("--exhibit", str(DEMO / "IMG_0401.jpg"), "--expect-head", "1:ffffffffffffffff"),
    lambda d: ("--expect-head",),                        # flag without a value
    lambda d: ("--expect-head", "--exhibit", str(DEMO / "IMG_0401.jpg")),
], ids=["tree-deleted", "leaf-dropped", "non-object-line", "exhibit-ignores-checkpoint",
        "empty-checkpoint", "checkpoint-swallows-flag"])
def test_verifier_fails_closed(bundle, tmp_path, attack):
    import shutil
    d = tmp_path / "b"
    shutil.copytree(bundle, d)
    p = _run(d, *attack(d))
    assert p.returncode != 0 and "\x1b[1;32mVERIFIED" not in p.stdout, p.stdout
    assert "Traceback" not in p.stderr, p.stderr
