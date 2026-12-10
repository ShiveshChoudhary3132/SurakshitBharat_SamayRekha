"""Ed25519 (RFC 8032), consistency proofs (RFC 9162 s.2.1.4), signed custody checkpoints."""
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from samay import custody
from samay.db import store
from samay.sakshya import seal
from samay.sakshya import verify_ledger as vl

VECTORS = [  # RFC 8032 s.7.1, tests 1 and 2
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
     "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
     "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
]


@pytest.mark.parametrize("sk,pk,msg,sig", VECTORS)
def test_ed25519_rfc8032_vectors(sk, pk, msg, sig):
    sk, pk, msg, sig = (bytes.fromhex(x) for x in (sk, pk, msg, sig))
    assert vl.ed25519_public(sk) == pk and vl.ed25519_sign(sk, msg) == sig
    assert vl.ed25519_verify(pk, msg, sig)
    assert not vl.ed25519_verify(pk, msg + b"x", sig)
    assert not vl.ed25519_verify(pk, msg, sig[:-1] + bytes([sig[-1] ^ 1]))


@pytest.mark.parametrize("n", range(1, 14))
def test_consistency_proofs_every_prefix(n):
    leaves = [vl.leaf_hash(bytes([i])) for i in range(n)]
    big = vl.tree_root(leaves)
    for m in range(1, n + 1):
        p = vl.consistency_proof(m, leaves)
        small = vl.tree_root(leaves[:m])
        assert vl.verify_consistency(m, n, small, big, p)
        if m < n:
            assert not vl.verify_consistency(m, n, vl.leaf_hash(b"forged"), big, p)
            other = vl.tree_root(leaves[:m - 1] + [vl.leaf_hash(b"changed")] + leaves[m:])
            assert not vl.verify_consistency(m, n, small, other, p)


def _ledger(tmp_path):
    c = store.connect(":memory:")
    for i in range(3):
        with c:
            custody.append(c, target_type="CASE", target_id=0, reviewer="IO", action="NOTE", reason=str(i))
    return c


def test_seal_signs_and_stays_consistent_as_ledger_grows(tmp_path):
    c = _ledger(tmp_path)
    s = seal.sign_checkpoint(c, "SI Rao", "T", key_dir=tmp_path)
    assert s["note"].startswith("samay-rekha/T\n4\n") and "\n\n— SI-Rao " in s["note"]
    with c:
        custody.append(c, target_type="CASE", target_id=0, reviewer="IO", action="NOTE", reason="later")
    (cp,) = seal.checkpoints(c)
    assert cp["signed_by"] == ["SI-Rao"] and cp["consistent_with_now"] and cp["problem"] is None
    rows = [dict(r) for r in c.execute("SELECT * FROM reviews ORDER BY id")]
    assert vl.check_signed_checkpoints(rows) == (None, 1)


def test_altered_note_or_rebuilt_ledger_fails(tmp_path):
    c = _ledger(tmp_path)
    seal.sign_checkpoint(c, "SI Rao", "T", key_dir=tmp_path)
    rows = [dict(r) for r in c.execute("SELECT * FROM reviews ORDER BY id")]
    cp = rows[-1]
    note = json.loads(cp["reason"])["note"]
    forged = dict(cp, reason=json.dumps({"note": note.replace("\n4\n", "\n3\n", 1)}))
    assert "does not verify" in vl.check_signed_checkpoints(rows[:-1] + [forged])[0]
    rebuilt = [dict(r, entry_hash="ab" * 32) if r["id"] == 2 else r for r in rows]
    assert "not the root" in vl.check_signed_checkpoints(rebuilt)[0]


def test_key_file_must_match_enrolment(tmp_path):
    c = _ledger(tmp_path)
    seal.key_for(c, "SI Rao", tmp_path)
    (tmp_path / "SI-Rao.ed25519").write_text("11" * 32)
    with pytest.raises(ValueError, match="does not match"):
        seal.key_for(c, "SI Rao", tmp_path)


def test_export_verifier_checks_seals(tmp_path):
    from samay.ingest import ingest_folder
    from samay.sakshya import export
    c = store.connect(":memory:")
    ingest_folder(c, Path(__file__).resolve().parents[2] / "data" / "case_DEMO-01" / "exhibits", case_id="E")
    seal.sign_checkpoint(c, "SI Rao", "E", key_dir=tmp_path / "k")
    export.build(c, "E", tmp_path, reviewer="IO")
    d = tmp_path / "x"
    zipfile.ZipFile(next(tmp_path.glob("*.zip"))).extractall(d)
    r = subprocess.run([sys.executable, str(d / "verify_ledger.py")], cwd=d, capture_output=True, text=True,
                       encoding="utf-8")
    assert r.returncode == 0 and "signed checkpoints: 1" in r.stdout


def test_key_created_concurrently_is_reused_not_overwritten(tmp_path, monkeypatch):
    """Another request creates the key between our exists() check and our create: we must read
    its key, not overwrite it (its public key may already be enrolled in the ledger)."""
    c = store.connect(":memory:")
    f = tmp_path / "Racer.ed25519"
    theirs = bytes(range(32))
    real_exists = Path.exists

    def exists_then_lose_race(self, *a, **k):
        if self == f:
            f.write_text(theirs.hex())  # the other request wins the race right now
            return False
        return real_exists(self, *a, **k)

    monkeypatch.setattr(Path, "exists", exists_then_lose_race)
    name, seed = seal.key_for(c, "Racer", tmp_path)
    assert seed == theirs and f.read_text() == theirs.hex()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_new_key_file_is_owner_only(tmp_path):
    seal.key_for(store.connect(":memory:"), "Owner", tmp_path)
    assert (tmp_path / "Owner.ed25519").stat().st_mode & 0o777 == 0o600


def test_a_checkpoint_does_not_vouch_for_an_edited_ledger(tmp_path):
    """The tree is over stored entry hashes, so editing an entry's text leaves the root alone; only
    the chain catches it. The checkpoint row must not say the ledger is fine meanwhile."""
    c = _ledger(tmp_path)
    seal.sign_checkpoint(c, "SI Rao", "T", key_dir=tmp_path)
    with c:
        c.execute("UPDATE reviews SET reason='edited' WHERE id=2")
    (cp,) = seal.checkpoints(c)
    assert not cp["consistent_with_now"] and "entry #2" in cp["problem"]
    with c:
        c.execute("UPDATE reviews SET reason='1' WHERE id=2")
    (cp,) = seal.checkpoints(c)
    assert cp["consistent_with_now"] and cp["problem"] is None
