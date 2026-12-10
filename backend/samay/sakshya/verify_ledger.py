"""Verify a Samay-Rekha export bundle. Standard library only: copy it anywhere and run

    python verify_ledger.py                 # the folder this script sits in
    python verify_ledger.py <folder | .zip>

It checks, offline:
  1. the custody ledger (ledger.jsonl) hash chain:
         entry_hash = SHA-256( prev_hash || canonical_json(entry) ), first prev_hash = 64 zeros;
  2. that every file listed in manifest.json has the SHA-256 it lists;
  3. that the documents named in the ledger's EXPORT_CREATED entry are the ones in the bundle;
  4. that every evidence file's inclusion proof in evidence_tree.json leads to the Merkle root the
     ledger recorded (RFC 9162 section 2.1 tree hashing).

    python verify_ledger.py --exhibit <file>

hashes one evidence file and proves it is among the exhibits this export certified, using only
its own audit path (a few hashes); the other exhibits are not needed.
Exit code 0 and a green line when all hold; exit code 1 and a red line naming the first problem.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

GENESIS = "0" * 64
FIELDS = ("id", "target_type", "target_id", "reviewer", "action", "reason", "ts")


def canonical(row: dict) -> str:
    return json.dumps({k: row[k] for k in FIELDS}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def entry_hash(prev: str, row: dict) -> str:
    return hashlib.sha256((prev + canonical(row)).encode("utf-8")).hexdigest()


def _reader(target: Path):
    if target.is_file() and zipfile.is_zipfile(target):
        z = zipfile.ZipFile(target)
        names = set(z.namelist())
        return (lambda n: z.read(n) if n in names else None)
    return (lambda n: (target / n).read_bytes() if (target / n).is_file() else None)


def check_chain(lines: list[str]) -> tuple[bool, str, list[dict]]:
    prev, expected = GENESIS, 1
    rows = []
    for n, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            return False, f"ledger line {n} is not valid JSON", rows
        if not isinstance(r, dict):
            return False, f"ledger line {n} is not a ledger entry (a JSON object)", rows
        if r.get("id") != expected:
            return False, f"entry #{expected} missing or out of order (found #{r.get('id')})", rows
        if r.get("prev_hash") != prev:
            return False, f"entry #{r['id']}: prev_hash does not match entry #{expected - 1}", rows
        if entry_hash(prev, r) != r.get("entry_hash"):
            return False, f"entry #{r['id']}: contents changed after it was written", rows
        rows.append(r)
        prev, expected = r["entry_hash"], expected + 1
    if not rows:
        return False, "ledger is empty", rows
    return True, f"chain of {len(rows)} entries intact", rows


def check_head(rows: list[dict], expect: str) -> str | None:
    """--expect-head N:HASH, a checkpoint written down earlier (case diary, custody form)."""
    n, _, h = expect.strip().partition(":")
    h = h.strip().lower()
    if not n.isdigit() or len(h) < 16:
        return "--expect-head must look like 123:3fa9c0d1e2b4a5f6 (entry number : at least 16 hex digits)"
    r = next((x for x in rows if x["id"] == int(n)), None)
    if r is None:
        return f"checkpoint entry #{n} is not in this ledger ({len(rows)} entries): truncated or replaced"
    if not r["entry_hash"].startswith(h):
        return f"entry #{n} hash {r['entry_hash'][:16]}... differs from the recorded {h[:16]}...: ledger rewritten"
    return None


# ------------------------------------------------------------------ Merkle tree (RFC 9162 s.2.1)
def leaf_data(file: str, sha256: str, size: int) -> bytes:
    return json.dumps({"bytes": size, "file": file, "sha256": sha256}, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def leaf_hash(data: bytes) -> bytes:
    return hashlib.sha256(b"\x00" + data).digest()


def node_hash(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def _split(n: int) -> int:
    k = 1
    while k * 2 < n:
        k *= 2
    return k  # largest power of two smaller than n


def tree_root(leaves: list[bytes]) -> bytes:
    """MTH over leaf hashes; the empty tree hashes to SHA-256 of nothing."""
    if not leaves:
        return hashlib.sha256(b"").digest()
    if len(leaves) == 1:
        return leaves[0]
    k = _split(len(leaves))
    return node_hash(tree_root(leaves[:k]), tree_root(leaves[k:]))


def audit_path(m: int, leaves: list[bytes]) -> list[bytes]:
    if len(leaves) <= 1:
        return []
    k = _split(len(leaves))
    if m < k:
        return audit_path(m, leaves[:k]) + [tree_root(leaves[k:])]
    return audit_path(m - k, leaves[k:]) + [tree_root(leaves[:k])]


def root_from_path(index: int, size: int, leaf: bytes, path: list[bytes]) -> bytes | None:
    """RFC 9162 s.2.1.3.2: recompute the root from one leaf and its audit path."""
    if index >= size:
        return None
    fn, sn, r = index, size - 1, leaf
    for p in path:
        if sn == 0:
            return None
        if fn & 1 or fn == sn:
            r = node_hash(p, r)
            while not fn & 1 and fn != 0:
                fn >>= 1
                sn >>= 1
        else:
            r = node_hash(r, p)
        fn >>= 1
        sn >>= 1
    return r if sn == 0 else None


def check_tree(tree: dict, recorded_root: str | None) -> str | None:
    if recorded_root is None:
        return "the ledger's EXPORT_CREATED entry records no evidence root"
    if tree.get("root") != recorded_root:
        return "evidence_tree.json root differs from the root the ledger recorded"
    if sorted(lf["index"] for lf in tree["leaves"]) != list(range(tree["size"])):
        # every remaining proof would still verify, so a dropped exhibit shows only here
        return f"evidence_tree.json lists {len(tree['leaves'])} leaves for a tree of {tree['size']}"
    for lf in tree["leaves"]:
        got = root_from_path(lf["index"], tree["size"], leaf_hash(leaf_data(lf["file"], lf["sha256"], lf["bytes"])),
                             [bytes.fromhex(h) for h in lf["proof"]])
        if got is None or got.hex() != recorded_root:
            return f"inclusion proof for {lf['file']} does not lead to the recorded root"
    return None


def prove_exhibit(target: Path, exhibit: Path, expect_head: str | None = None) -> tuple[bool, list[str]]:
    """Is this file one of the exhibits the export certified? Uses its audit path only."""
    read = _reader(Path(target))
    raw, tree_raw = read("ledger.jsonl"), read("evidence_tree.json")
    if raw is None or tree_raw is None:
        return False, ["ledger.jsonl or evidence_tree.json not found"]
    ok, msg, rows = check_chain(raw.decode("utf-8").splitlines())
    if not ok:
        return False, ["LEDGER BROKEN: " + msg]
    if expect_head is not None:  # a rebuilt ledger could otherwise "prove" any file
        bad = check_head(rows, expect_head)
        if bad:
            return False, ["CHECKPOINT FAILED: " + bad]
    tree = json.loads(tree_raw.decode("utf-8"))
    roots = [json.loads(r["reason"]).get("evidence_root") for r in rows if r["action"] == "EXPORT_CREATED"]
    data = Path(exhibit).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    out = [f"{Path(exhibit).name}: SHA-256 {sha}, {len(data)} bytes"]
    hit = [lf for lf in tree["leaves"] if lf["sha256"] == sha and lf["bytes"] == len(data)]
    if not hit:
        return False, out + ["NOT AN EXHIBIT of this export: no leaf has this hash"]
    lf = hit[0]
    got = root_from_path(lf["index"], tree["size"], leaf_hash(leaf_data(lf["file"], sha, len(data))),
                         [bytes.fromhex(h) for h in lf["proof"]])
    if got is None or got.hex() not in roots:
        return False, out + ["PROOF FAILED: the audit path does not lead to a root the ledger recorded"]
    out.append(f"leaf {lf['index']} of {tree['size']} ('{lf['file']}'), {len(lf['proof'])}-hash audit path "
               f"-> root {got.hex()[:16]}..., recorded in the ledger")
    return True, out


# ------------------------------------------------------------------ consistency proofs (RFC 9162 s.2.1.4)
def _subproof(m: int, leaves: list[bytes], b: bool) -> list[bytes]:
    n = len(leaves)
    if m == n:
        return [] if b else [tree_root(leaves)]
    k = _split(n)
    if m <= k:
        return _subproof(m, leaves[:k], b) + [tree_root(leaves[k:])]
    return _subproof(m - k, leaves[k:], False) + [tree_root(leaves[:k])]


def consistency_proof(m: int, leaves: list[bytes]) -> list[bytes]:
    """Proof that the tree of the first m leaves is a prefix of the tree of all of them."""
    return [] if m == 0 or m == len(leaves) else _subproof(m, leaves, True)


def verify_consistency(first: int, second: int, first_root: bytes, second_root: bytes, path: list[bytes]) -> bool:
    if first == second:
        return not path and first_root == second_root
    if first == 0 or first > second or not path and first != second:
        return first == 0 and first < second
    path = list(path)
    if first & (first - 1) == 0:  # an exact power of two: the old root is itself a node
        path = [first_root] + path
    fn, sn = first - 1, second - 1
    while fn & 1:
        fn >>= 1
        sn >>= 1
    fr = sr = path[0]
    for c in path[1:]:
        if sn == 0:
            return False
        if fn & 1 or fn == sn:
            fr, sr = node_hash(c, fr), node_hash(c, sr)
            while not fn & 1 and fn != 0:
                fn >>= 1
                sn >>= 1
        else:
            sr = node_hash(sr, c)
        fn >>= 1
        sn >>= 1
    return fr == first_root and sr == second_root and sn == 0


# ------------------------------------------------------------------ Ed25519 (RFC 8032 s.6, reference)
_P = 2 ** 255 - 19
_Q = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _recover_x(y: int, sign: int):
    if y >= _P:
        return None
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P)
    if x2 % _P == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P:
        return None
    return _P - x if (x & 1) != sign else x


_GY = 4 * pow(5, _P - 2, _P) % _P
_GX = _recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)


def _add(a, b):
    A, B = (a[1] - a[0]) * (b[1] - b[0]) % _P, (a[1] + a[0]) * (b[1] + b[0]) % _P
    C, D = 2 * a[3] * b[3] * _D % _P, 2 * a[2] * b[2] % _P
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F, G * H, F * G, E * H)


def _mul(s: int, pt):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _add(q, pt)
        pt = _add(pt, pt)
        s >>= 1
    return q


def _eq(a, b) -> bool:
    return (a[0] * b[2] - b[0] * a[2]) % _P == 0 and (a[1] * b[2] - b[1] * a[2]) % _P == 0


def _compress(pt) -> bytes:
    zi = pow(pt[2], _P - 2, _P)
    x, y = pt[0] * zi % _P, pt[1] * zi % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(b: bytes):
    if len(b) != 32:
        return None
    y = int.from_bytes(b, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _expand(seed: bytes):
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def _hq(b: bytes) -> int:
    return int.from_bytes(hashlib.sha512(b).digest(), "little") % _Q


def ed25519_public(seed: bytes) -> bytes:
    return _compress(_mul(_expand(seed)[0], _G))


def ed25519_sign(seed: bytes, msg: bytes) -> bytes:
    a, prefix = _expand(seed)
    pub = _compress(_mul(a, _G))
    r = _hq(prefix + msg)
    R = _compress(_mul(r, _G))
    s = (r + _hq(R + pub + msg) * a) % _Q
    return R + int.to_bytes(s, 32, "little")


def ed25519_verify(pub: bytes, msg: bytes, sig: bytes) -> bool:
    if len(sig) != 64:
        return False
    A, R = _decompress(pub), _decompress(sig[:32])
    s = int.from_bytes(sig[32:], "little")
    if A is None or R is None or s >= _Q:
        return False
    return _eq(_mul(s, _G), _add(R, _mul(_hq(sig[:32] + pub + msg), A)))


# ------------------------------------------------------------------ signed checkpoints (C2SP signed-note)
def ledger_leaves(rows: list[dict]) -> list[bytes]:
    return [leaf_hash(bytes.fromhex(r["entry_hash"])) for r in rows]


def checkpoint_body(origin: str, size: int, root: bytes) -> str:
    return f"{origin}\n{size}\n{base64.b64encode(root).decode()}\n"


def key_id(name: str, pub: bytes) -> bytes:
    return hashlib.sha256(name.encode() + b"\n" + b"\x01" + pub).digest()[:4]


def sign_note(body: str, name: str, seed: bytes) -> str:
    sig = ed25519_sign(seed, body.encode())
    return body + "\n" + f"\u2014 {name} {base64.b64encode(key_id(name, ed25519_public(seed)) + sig).decode()}\n"


def open_note(note: str, keys: dict[str, bytes]) -> tuple[str | None, list[str], str | None]:
    """(body, names whose signature verifies, problem). keys: signer name -> public key."""
    if "\n\n" not in note:
        return None, [], "not a signed note"
    body, sigs = note.split("\n\n", 1)
    body += "\n"
    good = []
    for line in sigs.splitlines():
        if not line.startswith("\u2014 "):
            continue
        try:
            name, b64 = line[2:].rsplit(" ", 1)
            raw = base64.b64decode(b64, validate=True)
        except ValueError:  # binascii.Error is a ValueError
            return body, good, f"malformed signature line: {line[:40]!r}"
        pub = keys.get(name)
        if pub is None:
            return body, good, f"signature by unknown key '{name}'"
        if raw[:4] != key_id(name, pub) or not ed25519_verify(pub, body.encode(), raw[4:]):
            return body, good, f"signature by '{name}' does not verify"
        good.append(name)
    return body, good, None if good else "no signature"


def check_signed_checkpoints(rows: list[dict]) -> tuple[str | None, int]:
    """Every CHECKPOINT_SIGNED entry: signature by an enrolled key, and the root it signed equals the
    Merkle root of the ledger's first N entries. Returns (problem, count)."""
    keys, n = {}, 0
    leaves = ledger_leaves(rows)
    for r in rows:
        if r["action"] == "KEY_ENROLLED":
            k = json.loads(r["reason"])
            keys[k["name"]] = base64.b64decode(k["public_key"])
        elif r["action"] == "CHECKPOINT_SIGNED":
            body, good, bad = open_note(json.loads(r["reason"])["note"], keys)
            if bad:
                return f"entry #{r['id']}: {bad}", n
            _origin, size, root = body.splitlines()
            size = int(size)
            if size > len(rows) or tree_root(leaves[:size]) != base64.b64decode(root):
                return f"entry #{r['id']}: signed root is not the root of the first {size} ledger entries", n
            n += 1
    return None, n


def verify_bundle(target: Path, expect_head: str | None = None) -> tuple[bool, list[str]]:
    read = _reader(Path(target))
    out = []
    raw = read("ledger.jsonl")
    if raw is None:
        return False, ["ledger.jsonl not found"]
    ok, msg, rows = check_chain(raw.decode("utf-8").splitlines())
    out.append(("ledger: " if ok else "LEDGER BROKEN: ") + msg)
    if not ok:
        return False, out
    out.append(f"head: entry #{rows[-1]['id']} {rows[-1]['entry_hash']} (write this down to detect later truncation)")
    bad, nsig = check_signed_checkpoints(rows)
    if bad:
        return False, out + ["SIGNED CHECKPOINT FAILED: " + bad]
    if nsig:
        out.append(f"signed checkpoints: {nsig}, each signed by an enrolled key over the ledger as it then stood")
    if expect_head is not None:
        bad = check_head(rows, expect_head)
        out.append(("CHECKPOINT FAILED: " + bad) if bad else f"checkpoint {expect_head.strip()} found in the chain")
        if bad:
            return False, out

    man_raw = read("manifest.json")
    if man_raw is None:
        return False, out + ["manifest.json not found"]
    manifest = json.loads(man_raw.decode("utf-8"))
    for name, meta in sorted(manifest["files"].items()):
        data = read(name)
        if data is None:
            return False, out + [f"FILE MISSING: {name}"]
        if hashlib.sha256(data).hexdigest() != meta["sha256"]:
            return False, out + [f"FILE CHANGED: {name} no longer matches its SHA-256 in manifest.json"]
    out.append(f"manifest: {len(manifest['files'])} files match their SHA-256")

    exports = [r for r in rows if r["action"] == "EXPORT_CREATED"
               and r["id"] == manifest.get("export_ledger_id")]
    if not exports:
        return False, out + ["no EXPORT_CREATED ledger entry matches manifest.json"]
    e = exports[0]
    if e["entry_hash"] != manifest.get("export_entry_hash"):
        return False, out + ["EXPORT_CREATED entry hash differs from manifest.json"]
    for name, sha in sorted(json.loads(e["reason"])["files"].items()):
        data = read(name)
        if data is None or hashlib.sha256(data).hexdigest() != sha:
            return False, out + [f"DOCUMENT CHANGED: {name} is not the one the ledger recorded at export"]
    out.append(f"export: ledger entry #{e['id']} records the documents in this bundle")
    tree_raw = read("evidence_tree.json")
    recorded_root = json.loads(e["reason"]).get("evidence_root")
    if tree_raw is None and recorded_root is not None:
        # manifest.json is not in the ledger, so a deleted tree could also be deleted from it
        return False, out + ["EVIDENCE TREE: evidence_tree.json is missing, but the ledger recorded an evidence root"]
    if tree_raw is not None:
        tree = json.loads(tree_raw.decode("utf-8"))
        bad = check_tree(tree, recorded_root)
        if bad:
            return False, out + ["EVIDENCE TREE: " + bad]
        out.append(f"evidence: {tree['size']} exhibit hashes, every inclusion proof leads to the recorded root")
    return True, out


def main(argv: list[str]) -> int:
    args = list(argv[1:])
    opts = {}
    for flag in ("--expect-head", "--exhibit"):
        if flag in args:
            i = args.index(flag)
            if i + 1 >= len(args) or args[i + 1].startswith("--") or not args[i + 1].strip():
                print(f"  {flag} needs a value; nothing was verified")
                return 2
            opts[flag] = args[i + 1]
            del args[i:i + 2]
    expect, exhibit = opts.get("--expect-head"), opts.get("--exhibit")
    if exhibit is not None and not Path(exhibit).is_file():
        # The exhibit is not in this bundle: the path is to the examiner's own copy of it.
        print(f"  --exhibit: no file at {exhibit} (give the path to your copy of the exhibit); nothing was verified")
        return 2
    target = Path(args[0]) if args else Path(__file__).resolve().parent
    ok, lines = (prove_exhibit(target, Path(exhibit), expect) if exhibit is not None
                 else verify_bundle(target, expect))
    if os.name == "nt":
        os.system("")  # enables ANSI colours in the Windows console
    green, red, reset = "\033[1;32m", "\033[1;31m", "\033[0m"
    for ln in lines:
        print("  " + ln)
    print((green + "VERIFIED" if ok else red + "VERIFICATION FAILED") + reset)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
