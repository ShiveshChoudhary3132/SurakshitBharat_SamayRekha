# Offline signed/witnessed custody checkpoints and uncertainty reporting for a BSA s.63 certificate-drafting tool

Scope: (A) adding offline Ed25519 signatures, signed tree heads, witness cosigning and consistency proofs to an existing SHA-256 hash-chained ledger and RFC 9162 Merkle tree; (B) recognised standards and wording for expressing confidence in digital-forensic findings. Constraints honoured: offline only (no RFC 3161 TSA, no online witness network). Everything here supports a draft for a human signatory. None of it is a legal opinion.

Verification legend: **[V]** means I read the primary source this session. **[S]** means it comes from a secondary source or a search snippet. **[U]** means it comes from background knowledge and I could not verify it this session. Confirm every [U] item before relying on it.

---

## A1. Checkpoint / signed-note format (C2SP) for signed tree heads

### Takeaway
Use the C2SP signed-note envelope with a tlog-checkpoint body. The body is origin, tree size and base64 root, each on its own line. Each signature line is `— <keyname> <base64(keyID||sig)>`. This is the format used by the Go checksum DB and Sigsum, and it is plain UTF-8 text. That suits a case diary: it can be printed, transcribed by hand, verified offline, and carry any number of extra signatures (officer, supervisor, witness) without re-signing.

### Cited Findings
- **Note structure [V].** The note text is UTF-8, has no control characters other than newline, and ends with a newline. One blank line separates the text from the signatures. Each signature line is an em dash (U+2014), a space, the key name, a space, the base64 signature and a newline. Key names must not contain spaces or `+`. — [C2SP signed-note](https://c2sp.org/signed-note)
- **Signature bytes [V].** The decoded signature is 4+n bytes: a 4-byte big-endian key ID, then the signature over the note text. Base64 must be canonical (RFC 4648), and decoders must reject non-canonical encodings. — [C2SP signed-note](https://c2sp.org/signed-note)
- **Ed25519 key ID [V].** `keyID = SHA-256(keyname || 0x0A || 0x01 || 32-byte Ed25519 pubkey)[:4]`. The signature is RFC 8032 Ed25519 over the note text. — [C2SP signed-note](https://c2sp.org/signed-note)
- **Verifier key ("vkey") [V].** The format is `<name>+<hex8 keyID>+<base64(sigtype||pubkey)>`. Do not reuse one public key across signature types. — [C2SP signed-note](https://c2sp.org/signed-note)
- **Verification rules [V].** Ignore signatures from unknown keys, including keys that match only the name or only the ID. If a signature from a known key fails, the client should reject the whole note. If no known key verifies, the client must reject. Verifiers must accept at least 16 signatures and should apply a maximum. — [C2SP signed-note](https://c2sp.org/signed-note)
- **Checkpoint body [V].**
  - The body has at least three lines: origin, tree size, and root hash.
  - Tree size is ASCII decimal with no leading zeros; an empty tree is `0`.
  - Root hash is the base64 RFC 6962 Merkle root.
  - Extension lines are optional and must be non-empty, but are NOT RECOMMENDED.
  - The spec's example body is `example.com/behind-the-sofa\n20852163\nCsUY...q2I=\n`.

  — [C2SP tlog-checkpoint](https://c2sp.org/tlog-checkpoint)
- **No equivocation [V].** The spec says "A log or cosigner MUST NOT sign any checkpoint which is inconsistent with any checkpoint it previously signed." It defines inconsistent as "no consistency proof can be built" between the two checkpoints. — [C2SP tlog-checkpoint](https://c2sp.org/tlog-checkpoint)
- **Signature types defined for checkpoints [V].**
  - *Ed25519 log signature* (type 0x01): signs the note text directly, is for the log itself, should be named with the log origin, and carries **no timestamp**.
  - *Ed25519 checkpoint cosignature* (type 0x04): carries an 8-byte timestamp, includes extension lines, and uses `keyID = SHA-256(name||0x0A||0x04||pubkey)[:4]`.
  - *ML-DSA-44 cosignature* (type 0x06): the spec now says this type SHOULD be used. It signs only the first three lines.

  — [C2SP tlog-checkpoint](https://c2sp.org/tlog-checkpoint)
- **Cosignature message [V].** The Ed25519 cosignature signs these newline-terminated lines: `cosignature/v1`, then `time <ascii-decimal>`, then origin, tree size, base64 root hash, and any extension lines. The output is an 8-byte big-endian timestamp followed by the signature. The message does not commit to the cosigner name, so one key must not be reused across cosigners. A cosignature asserts that the tree hash "is consistent with all other historical views of the log observed by the cosigner." — [C2SP tlog-cosignature](https://c2sp.org/tlog-cosignature)
- **A witness [V]** "verifies consistency proofs against a saved copy of the latest tree head seen so far." — [C2SP tlog-cosignature](https://c2sp.org/tlog-cosignature)
- **Ecosystem use [U].** The Go checksum database uses this note format (`golang.org/x/mod/sumdb/note`). Sigsum uses checkpoints plus witness cosignatures. — [golang.org/x/mod/sumdb/note](https://pkg.go.dev/golang.org/x/mod/sumdb/note), [sigsum.org](https://www.sigsum.org/) (not fetched)

### Inferences (concrete design)
- **Origin string.** Use a per-case, globally unique origin with no spaces. For example: `samay-rekha/<state>/<PS-code>/FIR-<no>-<yyyy>/custody`.
  - The origin should name the *case ledger*, not the software install. Each case is then its own log, and a key can never be tricked into cross-case confusion.
  - Use a separate origin for the exhibit Merkle tree, for example `.../exhibits`. Alternatively, keep a single tree whose leaves are the ledger entries.
- **Proposed checkpoint for the case diary:**
  ```
  samay-rekha/MH/PS0412/FIR-0123-2026/custody
  57
  q3V0...base64-root...=

  — samay-rekha/MH/PS0412/FIR-0123-2026/custody <b64(keyid||ed25519sig)>      (tool/log key, type 0x01)
  — io.MH.12345 <b64(keyid||ts8||sig)>                                         (Investigating Officer cosig, 0x04)
  — sho.MH.PS0412 <b64(keyid||ts8||sig)>                                       (Supervisor cosig, 0x04)
  ```
  - The officer and supervisor should be **cosigners (type 0x04)** rather than extra log signatures. Each then attests to a time and makes the no-equivocation promise.
  - Keep the hash-chain head out of extension lines, since the spec discourages them. Make the hash-chain head and the Merkle root the same commitment: define each ledger entry's leaf as `SHA-256(0x00 || canonical_entry_bytes)`. The chain head can stay as a secondary check.
- **Timestamps.** The cosignature timestamp is the signer's *claimed* clock time, not a trusted time. With no TSA, the draft certificate should say "time asserted by signer's device clock". The tool should record clock source and clock drift where known.
- **Paper path.**
  - Print the three body lines plus a short fingerprint in the case diary, for example the first 16 hex characters of SHA-256 over the whole signed note.
  - The officer signs by hand next to it, and the supervisor countersigns by hand.
  - The handwritten record becomes an *independent offline witness*. A later forged ledger cannot match an already-written diary root without a SHA-256 second preimage.
- **ML-DSA vs Ed25519.** Choose Ed25519 for now, because it is widely deployed and available in Python `cryptography`. Reserve signature type 0x06 for a later post-quantum migration. Because signed notes accept multiple signatures, both can coexist.

### Gaps
- I did not fetch the Sigsum or Go sumdb pages this session, so the "used by" claims are [U].
- c2sp.org pages are living specifications. Record the version or commit date that is implemented; I did not capture a version identifier.

---

## A2. Witness cosigning (Syta et al. 2016) adapted to an offline police setting

### Takeaway
CoSi's idea is that an authority's statement is accepted only once many independent witnesses have cosigned it. That forces any equivocation into view. Offline, the "witnesses" become a small fixed set of human-held keys: the supervisor, the station's malkhana in-charge, and the forensic lab examiner. Each keeps its own copy of the last checkpoint it signed and refuses to sign a non-extension. Use plain multiple Ed25519 cosignatures. CoSi's Schnorr aggregation is unnecessary at 2–5 witnesses.

### Cited Findings
- **Citation [S].** Syta, Tamas, Visher, Wolinsky, Jovanovic, Gasser, Gailly, Khoffi, Ford, "Keeping Authorities 'Honest or Bust' with Decentralized Witness Cosigning," IEEE S&P 2016, pp. 526–545, DOI 10.1109/SP.2016.38. — [arXiv 1503.08768](https://arxiv.org/abs/1503.08768); [EPFL Infoscience](https://infoscience.epfl.ch/record/221010)
- **Core claims [S].**
  - A witness group cosigns an authority's statements before clients accept them.
  - Even if a compromise goes unnoticed, cosigning guarantees the statement is exposed to scrutiny.
  - CoSi scales multisignatures over communication trees to more than 8,000 witnesses in under 2 seconds.

  — [DEDIS project page](https://dedis.cs.yale.edu/dissent/papers/witness-abs/); [arXiv 1503.08768](https://arxiv.org/abs/1503.08768)
- **Witness duty in C2SP [V].** A witness verifies a consistency proof against its saved latest tree head before cosigning. — [C2SP tlog-cosignature](https://c2sp.org/tlog-cosignature)

### Inferences (concrete design)
- **Offline witness protocol** (each step is a removable-media or QR hand-off):
  1. The tool emits a *witness request bundle*: `{new_checkpoint, old_size, consistency_proof}`.
  2. The witness's own device, a separate laptop or USB-held key, loads the witness's stored `last_signed[origin]`. If none exists (first use), it accepts on trust-on-first-use and records that.
  3. The witness device verifies the consistency proof from `last_signed.size` to `new.size` (algorithm in A3). It refuses if `new.size < last.size`, or if the sizes are equal but the roots differ.
  4. It cosigns with type 0x04, appends the line, and stores the new checkpoint as `last_signed`. It then writes the cosignature back to the bundle.
- **Threshold policy.**
  - At seizure: at least the IO's signature.
  - At handover to FSL or before the s.63 draft: IO plus supervisor, plus at least one independent witness such as the FSL examiner.
  - The draft certificate should list which checkpoints were cosigned by whom.
- **Equivocation evidence.** If a witness is shown two validly signed checkpoints for the same origin with no consistency proof between them, that pair is cryptographic proof of misbehaviour. The tool should be able to export such a pair.
- **Why not CoSi aggregation.** Aggregation saves bandwidth and size at thousands of witnesses. At under 10 witnesses, separate signature lines are simpler, can be audited individually, and match the signed-note design.

### Gaps
- Syta et al. targets online, many-witness settings. I found no published work on offline human-key witnessing in custody chains. The adaptation above is my own design.

---

## A3. Consistency proofs (RFC 9162 §2.1.4) to show the ledger was only appended to

### Takeaway
RFC 9162 defines how to generate and verify a proof, at most ceil(log2 n)+1 hashes long, that the tree of size m is a prefix of the tree of size n. Attach one proof between every pair of successive diary checkpoints. Then each handwritten diary root is cryptographically linked to the final root cited in the s.63 draft.

### Cited Findings
- **Hashing [V].** Leaf hash is `HASH(0x00 || d)`. Interior node hash is `HASH(0x01 || left || right)`. The split point k is the largest power of two less than n. The empty tree hashes to `HASH("")`. The domain-separation prefixes give second-preimage resistance. — [RFC 9162 §2.1.1](https://www.rfc-editor.org/rfc/rfc9162.html)
- **Generation, §2.1.4.1 [V].** `PROOF(m, D_n) = SUBPROOF(m, D_n, true)`.
  - If m = n: return `{}` when b is true, otherwise `{MTH(D_m)}`.
  - If m ≤ k: `SUBPROOF(m, D[0:k], b) : MTH(D[k:n])`.
  - If m > k: `SUBPROOF(m−k, D[k:n], false) : MTH(D[0:k])`.
  - The proof has at most ceil(log2 n)+1 nodes.

  — [RFC 9162 §2.1.4.1](https://www.rfc-editor.org/rfc/rfc9162.html)
- **Verification, §2.1.4.2 [V].** Inputs are `first`, `second`, `first_hash`, `second_hash` and `consistency_path`, with 0 < first < second.
  1. Fail if the path is empty.
  2. If `first` is a power of 2, prepend `first_hash` to the path.
  3. Set `fn=first−1` and `sn=second−1`.
  4. While `fn` is odd, shift `fn` and `sn` right.
  5. Set `fr=sr=path[0]`.
  6. For each subsequent node c:
     - Fail if `sn==0`.
     - If `fn` is odd or `fn==sn`: set `fr=H(0x01||c||fr)` and `sr=H(0x01||c||sr)`. Then, if `fn` is now even, shift both right until `fn` is odd or zero.
     - Otherwise: set `sr=H(0x01||sr||c)`.
     - Shift both right once.
  7. Succeed only if `fr==first_hash`, `sr==second_hash` and `sn==0`.

  — [RFC 9162 §2.1.4.2](https://www.rfc-editor.org/rfc/rfc9162.html)

### Inferences
- Handle the edge cases explicitly:
  - first = second: require equal roots and an empty proof.
  - first = 0: always consistent, with nothing to prove.
  - first > second: reject as "ledger shrank". This is a hard CONFLICT status.
- Ship test vectors. Build trees of sizes 1–64, then check every (m, n) proof against a brute-force recomputation of MTH(D[0:m]) from the stored leaves.
- Make the s.63 draft annexure a "custody checkpoint table", one row per diary checkpoint: size, root (short form), signers, and whether the consistency proof to the next row verified (Y/N). This is the human-readable form of the append-only claim.
- Inclusion proofs (§2.1.3) let the tool prove that a specific exhibit's hash is in the final tree. Pair each exhibit's hash in Part A/B of the Schedule with its inclusion proof.

### Gaps
- None for the algorithm itself. It is fully specified in RFC 9162, which is Experimental status (it obsoletes RFC 6962).

---

## A4. Python Ed25519, offline key storage and rotation

### Takeaway
`cryptography` (pyca) provides Ed25519 through OpenSSL. It works fully offline and supports encrypted PKCS#8 keys. Use one key per person per role. Store keys passphrase-encrypted on removable media, or on a hardware token where available. Record key enrolment and revocation as signed entries *in the ledger itself*, plus a printed key register.

### Cited Findings
- **pyca `cryptography` API [V].**
  - `Ed25519PrivateKey.generate()`, `.sign(data)` returning a 64-byte signature, `.public_key()`, and `Ed25519PrivateKey.from_private_bytes(32 bytes)`.
  - `Ed25519PublicKey.verify(sig, data)` returns None or raises `InvalidSignature`.
  - `private_bytes(Encoding.PEM, PrivateFormat.PKCS8, encryption)`, plus a Raw/Raw encoding.
  - Ed25519 was added in version 2.6. `private_bytes_raw()` and `public_bytes_raw()` were added in version 40.
  - Loading raises `UnsupportedAlgorithm` if the underlying OpenSSL lacks Ed25519.

  — [cryptography.io Ed25519 docs](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/)
- **Passphrase encryption [U].** `serialization.BestAvailableEncryption(passphrase)` is documented on the serialization page. I did not open that page; the Ed25519 page shows only `NoEncryption()`. — [cryptography.io serialization](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/serialization/)
- **Pure-Python fallbacks [U].** PyNaCl (libsodium bindings, not pure Python) and `ed25519` reference code from the RFC 8032 §6 Python sample. The RFC sample is not constant-time and should be used for verification only. — [RFC 8032 §6](https://www.rfc-editor.org/rfc/rfc8032#section-6) (not fetched)
- **ML-DSA in pyca [U].** I could not confirm whether pyca `cryptography` has shipped ML-DSA. — [cryptography.io](https://cryptography.io/)

### Inferences (concrete design)
- **Keys and roles.**
  - *Tool/log key*: per installation or per police station. Signs every checkpoint automatically (type 0x01).
  - *Officer key*: per IO, keyed by name and badge number (for example `io.MH.12345`). Type 0x04 cosigner.
  - *Supervisor key*: per SHO or supervising officer, by post.
  - *Witness key*: FSL examiner or another independent party.
  - Never share a key between roles. The C2SP cosignature message does not bind the signer name.
- **Storage.**
  - Store the key as encrypted PKCS#8 PEM (`BestAvailableEncryption`) on the officer's own USB stick, never on the shared workstation.
  - Unlock it in memory only for the duration of signing.
  - If a FIPS-style token or smartcard is available, prefer it. In India, Class-3 DSC USB tokens are common for IT Act signatures (see A5). They usually hold RSA or ECDSA keys, not Ed25519 [U].
- **Key register.**
  - Keep a printed and signed key register: vkey string, holder, post, enrolment date, and revocation date if any.
  - Also write a `KEY_ENROL` ledger entry, signed by the supervisor, containing the vkey.
  - Verification of a historical checkpoint then uses the keys valid at that tree size.
- **Rotation and compromise.**
  - Rotate by writing `KEY_ENROL(new)` and `KEY_RETIRE(old)` entries, signed by both the old key and the supervisor.
  - On suspected compromise, write a `KEY_REVOKE` entry with a "not trusted after tree size N" field. Signatures made after N with that key are then flagged REVIEW.
  - With no trusted time, revocation must be expressed in *tree-size terms*, not clock terms.
- **Backup.** A paper backup of the 32-byte seed (for example as hex) can be sealed in an envelope in the malkhana.
  - The trade-off: a backup allows recovery, but anyone holding a copy can sign as that officer.
  - Policy should say either "no backup; re-enrol on loss" (simpler, stronger) or "sealed envelope, logged when opened".

### Gaps
- Whether Indian Class-3 DSC tokens support Ed25519 is unverified. The likely answer is no; they support RSA-2048 or ECDSA [U].

---

## A5. Indian legal relevance: IT Act 2000 signatures and BSA s.63 certificates

### Takeaway
The BSA Schedule asks only for "(Name and signature)" in Part A and "(Name, designation and signature)" in Part B. It specifies no signature form. IT Act s.3A allows "electronic signatures" only for techniques listed in the Second Schedule. As far as I found, a bare self-generated Ed25519 key is not such a listed technique. So the tool's Ed25519 signatures should be presented as **technical integrity evidence attached to the certificate**, not as the legal signature on it. The Part A and Part B signatures should be wet-ink, or an IT-Act-compliant DSC or eSign, applied by the human signatory.

### Cited Findings
- **The Schedule certificate under s.63(4)(c) [V].**
  - Part A is filled by the party. It covers the device type (Computer/Storage Media, DVR, Mobile, Flash Drive, CD/DVD, Server, Cloud, Other), make/model/serial/IMEI/MAC, lawful control, and working properly.
  - Both parts record the hash value with an algorithm tick-box (SHA1 / SHA256 / MD5 / Other "Legally acceptable standard") and the note "Hash report to be enclosed with the certificate".
  - Both parts record Date (DD/MM/YYYY), Time (IST, 24-hour) and Place.
  - Part B is filled by the expert and is signed "(Name, designation and signature)".
  - No mention of electronic signature.

  — [BSA 2023 Schedule (advocatekhoj bare act)](https://www.advocatekhoj.com/library/bareacts/bharatiyaaakshya2023/b.php); official text: [India Code PDF](https://www.indiacode.nic.in/bitstream/123456789/20063/1/aa202347.pdf) (PDF not opened)
- **Pune Bar Association v. Union of India [S].** W.P.(C) 599/2026, decided 22 May 2026, reported as 2026 LiveLaw (SC) 551.
  - The Court upheld s.63(4) and the Schedule, including mandatory hash disclosure, as not arbitrary.
  - It held that a person with special skill in computer science or cyber forensics may sign Part B, not only a s.79A-notified Examiner.
  - It held that the contrary Madras High Court view is not binding precedent.

  — [LiveLaw report](https://www.livelaw.in/top-stories/supreme-court-rejects-challenge-to-s634-bsa-mandating-hash-value-disclosure-for-electronic-evidence-535950); [Verdictum](https://www.verdictum.in/supreme-court/qualification-section-39-bsa-not-restricted-section-79a-it-act-examiners-forensics-sign-part-b-certificate-1614860); [judgment PDF (LiveLaw)](https://www.livelaw.in/pdf_upload/2026/05/27/pune-bar-association-v-union-of-india-676590.pdf) (not opened)
- **IT Act s.3A [S].** Inserted by the 2008 amendment. A subscriber may authenticate an electronic record by an electronic signature or authentication technique that is reliable and specified in the Second Schedule. Reliability conditions include that any alteration to the signature, or to the information after signing, is detectable. The Central Government adds or removes techniques by notification. The 2008 amendment substituted "electronic signature" for "digital signature", and s.5 became "Legal recognition of electronic signatures". — [IT (Amendment) Act 2008, India Code](https://www.indiacode.nic.in/bitstream/123456789/15386/1/it_amendment_act2008.pdf); [CCA copy of Act](https://www.cca.gov.in/sites/files/pdf/ACT/ACT2000.pdf) (snippets only)
- **Second Schedule entries [S/U].** The Second Schedule lists e-authentication-based DSC issuance by a Certifying Authority (eSign). Asymmetric-crypto "digital signatures" are recognised via CCA-licensed Certifying Authorities [U]. — [IT Act text (search snippet)](https://www.cca.gov.in/sites/files/pdf/ACT/ACT2000.pdf)
- **Related BSA provisions [S/U].** A secondary source says the BSA carries forward opinion on electronic signatures at s.41(2) (formerly IEA s.47A) and proof of electronic signatures at s.66 (formerly s.67A). I did not open the text. — [India Code BSA PDF](https://www.indiacode.nic.in/bitstream/123456789/20063/1/aa202347.pdf)

### Inferences
- In the draft, describe Ed25519 cosignatures as "cryptographic integrity seals created by the tool and the named officers' keys". Do not call them "electronic signatures under the IT Act". A licensed-CA DSC or eSign would be needed for that, and that path is not offline (eSign is online; DSC tokens can sign offline, but their certificates need CA issuance and revocation checks) [U].
- Optionally, the human signatory can additionally sign the final PDF certificate with a DSC token. That is separate from the custody ledger.
- The Schedule's "Hash report to be enclosed" is the natural place for the annexure: SHA-256 per exhibit, inclusion proof, final signed checkpoint, the checkpoint table, and verification instructions.
- Keep SHA-256 as the reported algorithm. The tool should not offer MD5 or SHA-1 alone, even though the form lists them. If it reports them, it should do so only alongside SHA-256 and note their collision weakness.
- Mark the whole section in the tool UI as "for the signatory's information, not legal advice".

### Gaps
- I did not read the official India Code text of s.63, ss.39/41/66, or the IT Act Second Schedule in full.
- I found no authority on whether a s.63 certificate may itself be signed electronically, or how courts have treated non-CA cryptographic seals.

---

## B1. Standards landscape for reporting digital-forensic findings and uncertainty

### Takeaway
Two reporting modes are recognised:
- **Investigative.** The report explains findings and offers explanations. It does not state probative value.
- **Evaluative.** The report states the probability of the findings under at least two mutually exclusive propositions, as a likelihood ratio with a verbal equivalent. ENFSI 2015 and the UK FSR's FSR-GUI-0004 (v2, 2026) are the most concrete.

The ISO/IEC 27037/27042 and NIST SP 800-86 documents are process standards with little or no wording guidance.

### Cited Findings
- **ENFSI Guideline for Evaluative Reporting [V].** Approved version 3.0, foreword dated March 2015; STEOFRAE project.
  - Four requirements apply: **Balance, Logic, Robustness, Transparency**.
  - Balance: "If no alternative can be formulated, the value of the findings cannot be assessed," and the report must say it is not reporting value.
  - Logic: address the probability of the findings given the propositions, never the reverse, with no transposed conditional.
  - The report "shall contain an indication of the order of magnitude of the likelihood ratio."

  — [ENFSI Guideline (copy hosted by Roebuck Forensics)](https://roebuckforensics.com.au/wp-content/uploads/2024/07/ENFSI-Guideline.pdf), Guidance Note 1, pp.10, 16
- **ENFSI verbal scale [V], p.17.** Each band has two suggested phrasings:

  | LR | Phrasing 1 | Phrasing 2 |
  |---|---|---|
  | 1 | "do not support one proposition over the other" | "provide no assistance in addressing the issue" |
  | 2–10 | "weak support for the first proposition relative to the alternative" | "slightly more probable given one proposition relative to the other" |
  | 10–100 | "moderate support" | "more probable" |
  | 100–1000 | "moderately strong support" | "appreciably more probable" |
  | 1000–10,000 | "strong support" | "much more probable" |
  | 10,000–1,000,000 | "very strong support" | "far more probable" |
  | ≥1,000,000 | "extremely strong support" | "exceedingly more probable" |

  For LR values of 1/X, the same wording applies to the alternative proposition. — [ENFSI Guideline](https://roebuckforensics.com.au/wp-content/uploads/2024/07/ENFSI-Guideline.pdf)
- **ENFSI on investigative reporting [V].** It is "used when it is not possible to formulate a pair of competing propositions." The guideline's examples:
  - "could be explained by the following: … This is not an exhaustive list of possible explanations"
  - "In my opinion, the … is best explained by …", with other explanations considered and the reasons stated
  - "The observations … suggest that …"

  The glossary treats phrases like "consistent with" and "cannot be excluded" as *explanations*, not formal propositions. — [ENFSI Guideline](https://roebuckforensics.com.au/wp-content/uploads/2024/07/ENFSI-Guideline.pdf), glossary pp.19, 25
- **UK FSR, FSR-GUI-0004 [V].** "Forensic science activities: interpretation and communication", Version 2, updated 24 March 2026, issued under the FSR Act 2021 s.9.
  - Investigative interpretation is "findings driven" and gives no probative value.
  - Evaluative interpretation uses mutually exclusive propositions and an LR.
  - **Annex B verbal scale:**

    | LR (approx.) | Wording: the observations are … under one proposition than the other |
    |---|---|
    | 1–3 | "no more probable" |
    | 3–10 | "slightly more probable" |
    | 10–100 | "more probable" |
    | 100–1000 | "much more probable" |
    | 1000–10,000 | "very much more probable" |

  - "Consistent/commensurate/in keeping with" should be avoided in no-comment cases, because findings "may be consistent with a range of propositions, including the alternative" (Table 2, 9.1.9).
  - "Not appropriate to suggest any level of support for a proposition if only one proposition is available" (9.1.9).
  - Limitations must be stated; "the inherent uncertainty… should be acknowledged" (4.11.7).
  - Experts state the likely range of opinion as narrow, medium or broad (4.10.6).
  - Digital forensics is mentioned only in passing (for example, a cell-site example at 4.11.13).

  — [gov.uk FSR-GUI-0004](https://www.gov.uk/government/publications/forensic-science-activities-interpretation-and-communication-fsr-gui-0004/forensic-science-activities-interpretation-and-communication-accessible)
- **FSR-C-107 (digital forensics appendix) [S].** Issue 2 is now marked "Obsolete version". Its scope covered "identification, capture, preservation, investigation, evaluation, reporting". The FSR 2023 Code of Practice, which has a digital forensics section and an evaluative-opinions section, is marked archived or withdrawn. I could not confirm the current successor. — [FSR-C-107 Issue 2 (obsolete)](https://assets.publishing.service.gov.uk/media/6516d4427c2c4a000d95e2a1/107+FSR-C-107+Digital+forensics+2.0+-+Obsolete+version.pdf); [FSR 2023 Code (withdrawn copy)](https://assets.publishing.service.gov.uk/media/69aaf8756827004e30b8a4d9/WITHDRAWN_FINAL_2023.1.18_Code_of_Practice.pdf); [FSR development of evaluative opinions](https://www.gov.uk/government/publications/development-of-evaluative-opinions)
- **ISO/IEC 27037:2012 and 27042:2015 [U].** The ISO page returned HTTP 403. From background knowledge:
  - 27037 covers identification, collection, acquisition and preservation, and the principles of auditability, repeatability, reproducibility and justifiability.
  - 27042 covers analysis and interpretation, including competence, proficiency, and documenting the analysis so that another examiner can reproduce it.
  - Neither prescribes a verbal confidence scale.

  — [ISO/IEC 27042 page](https://www.iso.org/standard/44406.html), [ISO/IEC 27037 page](https://www.iso.org/standard/44381.html) (both unverified)
- **NIST SP 800-86 (2006) [U].** "Guide to Integrating Forensic Techniques into Incident Response". It covers a four-phase process (collection, examination, analysis, reporting). Its reporting guidance asks for alternative explanations, the audience, and actionable information. It has no confidence scale. — [NIST SP 800-86](https://csrc.nist.gov/pubs/sp/800/86/final) (not fetched)
- **SWGDE [U].** I did not retrieve SWGDE reporting documents, such as "SWGDE Best Practices for Digital Forensic Report Writing" or SWGDE documents on error mitigation. — [swgde.org documents](https://www.swgde.org/documents/published-complete-listing/) (not fetched)

### Inferences
- The tool almost never has data for a numerical LR. It should therefore **default to investigative-mode wording** and offer evaluative wording only when the signatory enters an explicit pair of propositions. This follows ENFSI Balance and FSR 9.1.9.
- Every finding should carry: the observation, its source artefacts, the method/tool and version, known limitations, and alternative explanations considered. This matches ENFSI Transparency, FSR 3.2.4, and 27042 reproducibility [U].

### Gaps
- I did not obtain full texts of ISO/IEC 27037/27042, NIST SP 800-86, the current FSR digital-forensics code, or SWGDE reporting documents.

---

## B2. Casey's C-scale (2002) and evaluative-opinion standardisation (2020); Bayesian and LR approaches

### Takeaway
Casey's Certainty Scale (C0–C6) grades confidence by evidence **provenance and corroboration**: tamper protection, number of independent sources, contradictions. It is not an LR. That fits an automated timeline tool well, since it can compute "independent sources agree" and "protected against tampering". Casey 2020 pushes the field toward ENFSI-style evaluative opinions with explicit propositions. Bayesian-network work (Kwan et al. 2008; Overill and colleagues) is possible but needs case-specific priors and conditional probabilities. It is not suited to automatic use.

### Cited Findings
- **C-scale definitions [S, partly U].** The labels below are from background knowledge, for Casey, "Error, Uncertainty and Loss in Digital Evidence," *International Journal of Digital Evidence* 1(2), 2002. A secondary study-notes page corroborates C0 = contradicts known facts, C1 = highly questionable, C2 = single source not protected against tampering, and C3 = tamper-resistant source but insufficient evidence for a firm conclusion. C4–C6 are [U].
  - **C0**: evidence contradicts known facts. *Erroneous/incorrect.*
  - **C1**: evidence is highly questionable. *Highly uncertain.*
  - **C2**: only one source of evidence, not protected against tampering. *Somewhat uncertain.*
  - **C3**: source(s) more difficult to tamper with, but not enough evidence for a firm conclusion, or unexplained inconsistencies exist. *Possible.*
  - **C4**: evidence protected against tampering, or multiple independent sources agree but are not protected. *Probable.*
  - **C5**: agreement of multiple independent, tamper-protected sources, with small uncertainties such as temporal error or data loss. *Almost certain.*
  - **C6**: evidence is tamper-proof or has high statistical confidence. *Certain.*

  — [knowt study notes on Casey (secondary)](https://knowt.com/note/5bfc44d8-8d08-4650-ba4f-b7757e965e27/Digital-Evidence-and-the-Law-Casey-Chap). The search result attributing the 2002 paper to Jaquet-Chiffelle, Casey, Pollitt and Gladyshev appears to conflate it with a later co-authored work. I believe the 2002 IJDE paper is by Casey alone [U].
- **Casey 2020 [S].** "Standardization of forming and expressing preliminary evaluative opinions on digital evidence," *Forensic Science International: Digital Investigation* 32 (2020) 200888, DOI 10.1016/j.fsidi.2019.200888.
  - Casey's related commentary argues that experts often present digital evidence "as fact" when they are actually giving an opinion.
  - He defines evaluation as a structured approach to assigning a value to the observed evidence in light of at least two competing, mutually exclusive claims.
  - He ties this to the Case Assessment and Interpretation (CAI) model.

  — [Scilit record](https://www.scilit.net/publications/0e75e993108c34ec901de4a1d2035e28); [Casey, CACM blog "On Expert Testimony: A Response"](https://cacm.acm.org/blogcacm/on-expert-testimony-a-response). I did not read the full text, so the paper's specific scale and template details are unverified.
- **Follow-on work [S].** AlBusaidi et al. (2025), "Toward a unified methodology for preliminary digital evidence assessment," builds on Casey 2020. — [AAFS listing](https://www.aafs.org/research/toward-unified-methodology-preliminary-digital-evidence-assessment-standardizing-forensic)
- **Kwan, Chow, Law, Lai, "Reasoning about evidence using Bayesian networks" [U].** IFIP WG 11.9, *Advances in Digital Forensics IV*, Springer 2008. It applies a Bayesian network to a BitTorrent piracy case (the HK "Big Crocodile" case) to compute the posterior of the hypothesis. — [Springer DOI 10.1007/978-0-387-84927-0_22](https://doi.org/10.1007/978-0-387-84927-0_22) (not fetched)
- **Overill and colleagues [U].** Includes Overill, Silomon, Kwan et al., for example "A cost-effective model for digital forensic investigations" (IFIP 2009/2010) and work on "digital meta-forensics", which quantifies the probative value of digital evidence and uses Bayesian/complexity measures to prioritise hypotheses. I could not verify exact titles or years. — (no source retrieved)
- **Caveat on verbal scales [S].** Verbal qualifiers are prone to misunderstanding, cannot be coherently combined, and do not replace numbers. — [arXiv 2401.01809](https://arxiv.org/pdf/2401.01809)

### Inferences
- The C-scale is the right *internal* confidence ontology for an automated tool, because its criteria can be computed:
  - Count independent sources for an event: for example, the $MFT timestamp, the $UsnJrnl entry, an EVTX record, and a browser DB.
  - Note tamper protection, such as signed logs, a write-blocked image, or a verified hash.
  - Detect contradictions.
- Use ENFSI/FSR wording only when the human supplies propositions. Never let the tool assign an LR by itself.

### Gaps
- I did not obtain the full text of either Casey paper. Verify the C4–C6 wording and Casey 2020's recommended template against the originals.
- I did not verify the Overill/Silomon citations.

---

## B3. Mapping tool statuses to recognised scales, with wording templates

### Takeaway
Map each internal status to (i) a Casey C-level, which describes the strength of the underlying data, and (ii) an investigative-mode phrase that avoids claiming support for an unstated proposition. Offer ENFSI/FSR evaluative wording only through an explicit "propositions entered by signatory" path. Every output sentence should state the observation, the sources and the limitation, and should end with a draft-for-review marker.

### Cited Findings (basis for the mapping)
- Investigative reports explain findings without probative value. "Support" requires at least two propositions. — [FSR-GUI-0004 §2.2.2, §9.1.9](https://www.gov.uk/government/publications/forensic-science-activities-interpretation-and-communication-fsr-gui-0004/forensic-science-activities-interpretation-and-communication-accessible); [ENFSI glossary](https://roebuckforensics.com.au/wp-content/uploads/2024/07/ENFSI-Guideline.pdf)
- "Consistent with" is weak, because findings may be consistent with the alternative too. Avoid it, or pair it with the alternatives. — [FSR-GUI-0004 Table 2 / 9.1.9](https://www.gov.uk/government/publications/forensic-science-activities-interpretation-and-communication-fsr-gui-0004/forensic-science-activities-interpretation-and-communication-accessible)
- If no alternative proposition exists, state that the value of the findings is not being assessed. — [ENFSI Guidance Note 1](https://roebuckforensics.com.au/wp-content/uploads/2024/07/ENFSI-Guideline.pdf)
- C-level criteria are listed in B2 [S/U].

### Inferences (proposed mapping; my design, not from any standard)

| Tool status | Trigger (computable) | Casey level | Draft wording template (investigative mode) |
|---|---|---|---|
| **CONFLICT** | Sources disagree beyond the stated clock tolerance; or the ledger consistency proof fails; or a checkpoint signature fails | C0–C1 | "The examined records contain conflicting information regarding {event}: {source A} records {value A}, whereas {source B} records {value B}. The difference ({Δ}) exceeds the tolerance of {tol} assumed for {clock source}. No conclusion on {event} is drawn from these records until the conflict is explained. Possible explanations include {clock change / time-zone misinterpretation / later modification / tool parsing error}; this list is not exhaustive." |
| **INSUFFICIENT_DATA** | Zero or one artefact; required source missing or unparsed; data loss detected | C1–C2 (or "not assessed") | "Only {n} record(s) relating to {event} were available ({source}), and this source is not protected against alteration. The available data are insufficient to form an opinion on {event}. {Missing sources} were not available / could not be processed ({reason})." |
| **REVIEW** | A single tamper-resistant source; or multiple sources with an unexplained minor inconsistency; or a key revoked after the signing size; or a parser warning | C3 | "The records indicate that {event} occurred at approximately {t} ± {tol} ({time basis}). This is based on {sources}. {Inconsistency/limitation}. This finding requires review by the examiner before it is relied upon." |
| **MEDIUM** (if used) | Two or more independent sources agree, but none is tamper-protected; or one tamper-protected source | C4 | "{Source A} and {source B}, which are recorded independently by {mechanisms}, both record {event} at {t} ± {tol}. Neither source is protected against deliberate alteration. No record examined contradicts this." |
| **HIGH** | Two or more independent sources agree within tolerance; image hash verified; custody checkpoints consistent and cosigned; no contradictions | C5 (never C6 automatically) | "{Event} is recorded at {t} ± {tol} ({time basis}) by {n} independent sources ({list}), which agree within the stated tolerance. The evidential image was verified against SHA-256 {hash} and the custody log is consistent from checkpoint {size₁} to {size₂}. Residual uncertainties: {clock accuracy, time-zone interpretation, possible data loss}. This describes what the records show; it does not by itself establish who performed {event}." |

**Evaluative template.** Unlock it only when the signatory enters Hp and Hd. The numbers and wording come from ENFSI and FSR, but the band must be **chosen by the human**:

> "I have considered two propositions: (Hp) {…}; (Hd) {…}. In my opinion the findings are {slightly more / more / appreciably more / much more / far more} probable if Hp is true than if Hd is true. [This corresponds to {weak / moderate / moderately strong / strong / very strong} support for Hp rather than Hd on the ENFSI (2015) scale.] This assessment is based on {data/experience} and is conditional on {background information}; if this information changes, the assessment may change."

**Forbidden phrasing in tool output.** Enforce this with a linter:
- "proves", "confirms that the accused", "beyond doubt", "certain", "C6".
- Any probability of a *proposition*, such as "it is 95% likely that X did…". That is a transposed conditional (ENFSI Logic).
- A bare "consistent with" unless it is followed by "…and also with {alternatives}".
- "supports" without an explicit alternative proposition (FSR 9.1.9).

**Mandatory footer on every draft:**

> "DRAFT generated by {tool} v{ver} for review by the signatory. It is not an expert opinion or legal advice until adopted, amended and signed by the competent person. Times are as recorded by the source systems, interpreted as {TZ}; the tool has not independently verified device clocks."

**Certificate tie-in.** Part B's signatory is a human expert, whom *Pune Bar Association* allows to be any person with cyber-forensic expertise [S]. The tool's status column belongs in the enclosed hash report or annexure, not in the certificate body. The Schedule form has no field for confidence.

### Gaps
- No standard maps automated tool statuses to the C-scale or the ENFSI scale. The table above is a proposal and should be reviewed by a practising examiner.
- I did not review SWGDE wording guidance, which might offer US-practice phrasings to compare against.
