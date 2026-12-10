"""Signed custody checkpoints ("integrity seals").

A checkpoint states the ledger's size and the RFC 9162 Merkle root over its entry hashes, in the
C2SP tlog-checkpoint form (origin, size, base64 root), and is signed in the C2SP signed-note form
with Ed25519 (RFC 8032). A person signs with their own key; the same checkpoint can carry a
second signature (a supervisor as witness). The note is written into the ledger as a
CHECKPOINT_SIGNED entry, so the export carries it and verify_ledger.py checks it offline.

Why it helps beyond the hash chain: a chain can be rebuilt from scratch by whoever holds the
database. A signed checkpoint can only be produced with the signer's key, and a later ledger
must contain it as a prefix (RFC 9162 consistency proof), so a rebuilt or cut-down ledger is
caught by anyone holding an earlier signed checkpoint.

These seals are technical integrity evidence enclosed with the hash report. They are not
electronic signatures under the IT Act 2000 (s.3A recognises only Second Schedule techniques),
and they do not replace the signatures the BSA s.63 certificate itself requires.

Keys: a 32-byte Ed25519 seed per signer in var/keys/<name>.ed25519 (hex), created on first use
from the OS random source and enrolled in the ledger (KEY_ENROLLED: name, public key, key ID).
Keep the key file on removable media in the signer's custody; anyone with it can sign as them.
"""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path

from samay import custody
from samay.sakshya import verify_ledger as vl

KEY_DIR = Path(os.environ.get("SR_KEY_DIR", Path(__file__).resolve().parents[3] / "var" / "keys"))


def _name(signer: str) -> str:
    n = re.sub(r"[^A-Za-z0-9._-]+", "-", signer.strip()).strip("-")
    if not n:
        raise ValueError("signer name is required")
    return n


def _rows(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM reviews ORDER BY id")]


def enrolled(conn) -> dict[str, bytes]:
    return {json.loads(r["reason"])["name"]: base64.b64decode(json.loads(r["reason"])["public_key"])
            for r in _rows(conn) if r["action"] == "KEY_ENROLLED"}


def key_for(conn, signer: str, key_dir: Path | None = None) -> tuple[str, bytes]:
    name = _name(signer)
    d = key_dir or KEY_DIR
    f = d / f"{name}.ed25519"
    if f.exists():
        seed = bytes.fromhex(f.read_text().strip())
    else:
        d.mkdir(parents=True, exist_ok=True)
        seed = os.urandom(32)
        # O_EXCL: never overwrite a key another request has just created (its public key may already
        # be enrolled). 0o600: the seed lets anyone sign as this person (no effect on Windows ACLs).
        try:
            fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            seed = bytes.fromhex(f.read_text().strip())
        else:
            with os.fdopen(fd, "w") as fh:
                fh.write(seed.hex())
    pub = vl.ed25519_public(seed)
    known = enrolled(conn).get(name)
    if known is None:
        with conn:
            custody.append(conn, target_type="CASE", target_id=0, reviewer=signer.strip(), action="KEY_ENROLLED",
                           reason=json.dumps({"name": name, "public_key": base64.b64encode(pub).decode(),
                                              "key_id": vl.key_id(name, pub).hex()}, sort_keys=True))
    elif known != pub:
        raise ValueError(f"key file for '{name}' does not match the key enrolled in the ledger")
    return name, seed


def sign_checkpoint(conn, signer: str, case_id: str, key_dir: Path | None = None) -> dict:
    v = custody.verify(conn, rehash_files=False)
    if not v.ok:
        raise ValueError(f"ledger does not verify ({v.problem}); nothing to seal")
    name, seed = key_for(conn, signer, key_dir)
    rows = _rows(conn)
    root = vl.tree_root(vl.ledger_leaves(rows))
    note = vl.sign_note(vl.checkpoint_body(f"samay-rekha/{case_id}", len(rows), root), name, seed)
    with conn:
        e = custody.append(conn, target_type="CASE", target_id=0, reviewer=signer.strip(),
                           action="CHECKPOINT_SIGNED", reason=json.dumps({"note": note}, sort_keys=True))
    return {"note": note, "size": len(rows), "root": root.hex(), "ledger_entry": e["id"], "signer": name}


def checkpoints(conn) -> list[dict]:
    """Every signed checkpoint, re-checked now, with a consistency proof from it to today's ledger."""
    rows = _rows(conn)
    leaves = vl.ledger_leaves(rows)
    now_root = vl.tree_root(leaves)
    # The tree is over the stored entry hashes, so an entry whose text was edited in place leaves the
    # root unchanged; only the chain shows it. A checkpoint vouches for nothing while the chain fails.
    chain = custody.verify(conn, rehash_files=False)
    chain_bad = None if chain.ok else (f"the ledger itself does not verify ({chain.problem}, entry "
                                       f"#{chain.first_bad_id}), so no checkpoint vouches for it")
    keys, out = {}, []
    for r in rows:
        if r["action"] == "KEY_ENROLLED":
            k = json.loads(r["reason"])
            keys[k["name"]] = base64.b64decode(k["public_key"])
        if r["action"] != "CHECKPOINT_SIGNED":
            continue
        note = json.loads(r["reason"])["note"]
        body, good, bad = vl.open_note(note, keys)
        _o, size, root = body.splitlines()
        size, root = int(size), base64.b64decode(root)
        proof = vl.consistency_proof(size, leaves)
        bad = bad or chain_bad
        ok = bad is None and vl.verify_consistency(size, len(leaves), root, now_root, proof)
        out.append({"ledger_entry": r["id"], "signed_by": good, "size": size, "root": root.hex(), "note": note,
                    "ts": r["ts"], "problem": bad, "consistent_with_now": ok, "proof_hashes": len(proof)})
    return out
