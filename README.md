# Samay-Rekha — evidence timeline fusion with source traceability

Offline prototype for the Surakshit Bharat Innovation Challenge. All data is synthetic
(see `data/DATA_PROVENANCE.md`).

**Status: build steps 1–11.** Vertical slice, custody ledger + verify, five timezone classes,
call log / CDR / photo EXIF / file-listing / SMS adapters, anchor matching, clock-skew solver, YAML conflict rule bank (`rules/`),
Pramaan-Check file-integrity checks for JPEG and PDF (`backend/samay/pramaan/`),
Dhan-Jaal money trail from bank statements (`backend/samay/dhanjaal/`),
human review with re-propagation (`backend/samay/review.py`),
Section 63 checklist + export bundle (`backend/samay/sakshya/`),
`make eval` scoring against ground truth (`backend/samay/evaluate.py`),
seizure memo OCR + IMEI check (`backend/samay/seizure/`), and the research-backed upgrades below.

Dhan-Jaal parses three statement layouts and matches accounts across them by bank code, last 4
digits and holder name. It builds the money graph (`entities` / `edges`; every edge points at one
statement row: file SHA-256, page, table, row) and flags rapid pass-through, fan-in, fan-out,
structuring under ₹50,000, circular flows, scatter-gather (one account pays three or more,
which each pay the same account on, every onward payment after its receipt) and gather-scatter
(three or more pay in, then three or more are paid out, after the first payment in). All are REVIEW leads, with thresholds in
`dhanjaal/thresholds.yaml`. A statement whose running balance does not reconcile is marked
"unreliable, verify manually", and edges that only it shows are drawn dashed. Bank SMS on the
handset are matched to statement rows (amount + last 4 + reference) as clock anchors against
the bank's server clock. A forwarded copy of an SMS inside WhatsApp is never used as an anchor.

"Trace" on an account or an arrow follows the money forward in time and lists the accounts it
reaches by layer (layer 1 received it directly). Money moves on only after it arrived. Each hop
gets two bounds. *At most* is everything traced that could have arrived before the payment, less
what surely left already. *At least* is the lowest intermediate balance rule: traced money in an
account can never exceed its printed running balance, so a debit that takes the balance below
the traced amount held must have carried the difference (only on statements that reconcile). An
account not in the list was not reached through these statements. Accounts with no statement are marked
"onward movement unknown" rather than treated as the end of the trail (`dhanjaal/trace.py`).

Clock anchors with a one-sided delay are modelled explicitly (`clock/anchors.py`, `AnchorRule`):

| Delay | Assumed range |
|---|---|
| bank SMS arrives after posting | 0–5 s |
| file written after the shutter | 0–2 s |
| photo sent on WhatsApp after capture | 0–120 s |

The solver subtracts the midpoint of each range. The uncertainty about the typical delay is shared
by every anchor of that rule, so more anchors cannot shrink it. It is propagated into each device's
σ, and so into every interval. These ranges are stated assumptions, not measurements.

Each solved clock is then tested against the constant-offset assumption (`clock/modelcheck.py`):
a drifting clock (offset + rate beats a constant by BIC > 6, at least 4 anchors), a clock reset
(two constant offsets beat one), and an offset that is a whole number of quarter-hours (a clock
set to another time zone). A leave-one-out check names an anchor that alone moves the offset by
more than 2σ and that the other anchors contradict (z > 3.5): a likely wrong match. When drift, a
reset and one wrong anchor could each explain the readings, the lowest BIC is reported and the
runner-up named. Each is a REVIEW finding; the constant correction stays in place.
`clock/scenarios.py` scores these checks on 1,000 seeded fault scenarios (eval section 9).

Seizure memo (`seizure_memo.pdf`, a scanned bilingual form): OCR with Tesseract `eng+hin`. The
date and time of seizure become a SEIZURE event (no zone on the memo, so amber, and tied to no
device clock). Every IMEI is tested against its Luhn check digit (3GPP TS 23.003). In the demo,
IMEI 1 has two adjacent digits swapped: it is a REVIEW finding that lists the valid numbers one
swap away and chooses none. Each IMEI line is read a second time, digits only; if the two
readings disagree that is its own REVIEW finding. Clicking the event shows the OCR line and the
scanned strip it came from. The Ledger tab shows what the memo says and can pre-fill "Record
seizure time"; a person still records it. Tesseract: on PATH, `SR_TESSERACT`, or the default
Windows install path; without it the memo is reported as not read (INSUFFICIENT_DATA).

Optional local LLM (`seizure/llm.py`): off unless `SR_LLM=1`. Ollama on this machine only
(`SR_OLLAMA_URL` must be a loopback address), model `SR_MODEL` (default
`qwen2.5:7b-instruct-q4_K_M`, fallback `qwen2.5:3b-instruct-q4_K_M`), temperature 0, JSON-schema
output. It copies descriptive fields (make and model, seized from, place, officer, witnesses).
A value is kept only if it occurs literally in the OCR text, otherwise it is CANNOT-DETERMINE.
No finding, check or certificate field reads it. No model is downloaded by setup; to use it:
`ollama pull qwen2.5:7b-instruct-q4_K_M`.

Review: click any event for Accept / Reject / Correct, or any finding for Accept / Dismiss as
false alarm. Every decision is a custody-ledger entry. Reject, Dismiss and Correct need a typed
reason. Decisions are keyed by file SHA-256 + locator (or a finding fingerprint), so they survive
re-ingest. Correct declares the time zone a file was written in. It only applies to files that
state no offset of their own, and the result stays amber (TZ_INFERRED, ±1 h). Reject and Correct
re-run the whole analysis and show a diff: which events moved and by how much, clock changes, and
findings added or removed. Reopen and Revert undo a decision the same way.

Section 63 export (tab "Section 63 export"): a checklist per exhibit, PASS / FAIL /
CANNOT-DETERMINE per item, each citing its clause of BSA 2023 s.63 or the Schedule. The items and
clauses are in `sakshya/checklist.yaml`. PASS means only that the tool could show the item from the
evidence folder and the ledger. Device particulars, manner of extraction, regular use and signature
are always CANNOT-DETERMINE, and a dismissed flag never becomes PASS. "Build export bundle" writes a
zip to `var/exports/` containing:
- `timeline.pdf`: events, clocks, findings and reviewer decisions
- `section63_draft.pdf`: the checklist, draft Part A / Part B certificates per device grouping with
  hashes filled and every unverifiable field blank, and a hash report
- `section63_checklist.json`
- `ledger.jsonl`
- `evidence_tree.json`: a Merkle tree (RFC 9162) over every exhibit's hash, with each exhibit's
  audit path. The root is in the EXPORT_CREATED ledger entry. `python verify_ledger.py --exhibit FILE`
  shows that one copy is among the certified exhibits without the others.
- signed checkpoints, if any were made: "Seal the ledger" signs the ledger's size and Merkle root
  (C2SP checkpoint and signed-note formats, Ed25519 per RFC 8032, implemented in the verifier
  itself) with the signer's own key in `var/keys/`. A later ledger must extend every signed
  checkpoint (RFC 9162 consistency proof). These are integrity seals for the hash report, not IT
  Act electronic signatures, and they do not replace the certificate's signatures.
- `verify_ledger.py`: standard library only; prints green VERIFIED, or red naming the first changed
  entry or file
- `manifest.json`

The document hashes are recorded in the ledger as EXPORT_CREATED. A hash chain can still be cut
short, or rebuilt, without breaking. So "Verify ledger integrity" shows the head (entry number and
hash) to write in the case diary or custody form. Paste it back later, or run
`python verify_ledger.py --expect-head N:HASH` on an export, to catch truncation or a rebuild. Export is refused while the ledger
or any evidence file fails verification. It is a draft for a qualified signatory, not a legal opinion.

Re-ingest checks each file against its first registration in the ledger. If a file's bytes differ,
the ingest records INTAKE_HASH_CHANGED and raises CUST-002 (CONFLICT). A file that has gone missing
raises CUST-003. Both findings survive re-analysis, and export is held until a reviewer records a
decision on them. A file that was changed and later put back is still reported (CUST-002, "now
matches it again"), because the ledger keeps the changed copy. After that decision, verify reports the old registration as superseded (with
who decided it and the ledger entry number) instead of failing. Each file is parsed all-or-nothing:
a file that cannot be read adds none of its rows, gets a PARSE_FAILED entry, and the other files
are still analysed.

Pramaan-Check is structural only: quantisation tables, segment markers, EXIF dates, dimensions,
messaging-app re-encode fingerprint, PDF revisions, signature byte-range coverage, metadata
agreement, and which objects were added or replaced after a signature (page content,
annotations, form fields, metadata), checked against DocMDP certification permissions when the
document is certified. Shadow-attack traces (Mainka, Mladenov & Rohlmann, NDSS 2021): an object
whose type changes after signing, an object defined twice inside one signed revision, or a
changed permanent /ID.

Wording (`samay/reporting.py`): every finding is a lead, not an evaluative opinion. Each status
carries a strength in the vocabulary of Casey's certainty scale, capped at C4 ("probable") for
automated checks. A test fails the build if any rule or produced finding says "proves",
"authentic", "consistent with" and similar, unless negated ("not proof"). It does not detect AI-generated or AI-manipulated media, and it does not validate
PDF signatures cryptographically. The EXIF thumbnail check needs ExifTool: put `exiftool.exe`
on PATH or set `SR_EXIFTOOL` to its full path. Without it, that one check reports "not checked".

## Patterns (`backend/samay/patterns/`)

A pipeline step after the conflict rules. Every result is a REVIEW lead that cites each row it
counted; none is a conclusion. Thresholds live in `patterns/thresholds.yaml`, scam wording in
`patterns/phrases.yaml`. Time-of-day rules use corrected times and skip records still uncertain by
more than 20 minutes; times are shown with their offset (UTC+05:30 by default).

| Rule | What it reports |
|---|---|
| `PAT-ROUTINE` | The same activity (calls or messages with one person, payments to one account, one CCTV channel) in the same hour-long window on at least 3 days and 60% of active days. |
| `PAT-SILENCE` | A gap with no records where the source's own hourly profile expects at least 7. |
| `PAT-BURST` | An hour with at least 8 records and a Poisson probability of 0.1% or less against the source's usual rate. |
| `PAT-NEW-CONTACT` | A party first seen 2+ days into the records who then appears in 8+ records within 48 h. |
| `PAT-SEQUENCE` | A chain of 2-3 steps across kinds of record (call, message, payment, CCTV) repeated without shared records, and more often than chance would give. |
| `PAT-SHORT-LIVED` | A party busy for at most 48 h (6+ records) in a case covering 4+ days, then silent. |
| `PAT-SHARED-CONTACT` | A party in touch with 2+ people whose own records are in the case. |
| `PAT-PHRASE` | One sender using wording from a scam-script category in 2+ messages (bank SMS alerts excluded). |
| `PAT-TEMPLATE` | The same message of 6+ words sent 3+ times, numbers aside. |
| `PAT-CROSS-CASE` | Phone numbers, accounts, IMEIs or file hashes also present in another case in the same database. Uploads each have their own database, so they are never compared. Off with `cross_case.enabled: false`. |

Records that are one act seen twice (a call in the handset log and the operator's records; a bank
SMS and its statement row) are counted once. A person seen under several names or numbers is joined
only where the evidence ties them, and the finding lists those reasons.

## Run (Windows, no Docker needed)
```powershell
.\scripts\setup.ps1   # once: venv (Python 3.12), npm install, generate demo case
.\scripts\dev.ps1     # API on :8000, UI on http://localhost:3000
.\scripts\test.ps1    # pytest
.\scripts\eval.ps1    # metrics against ground truth (macOS/Linux: make eval)
```

### Using the interface
- **Overview** is the place to start. It shows:
  - what needs a reviewer;
  - findings by label (click a row to open them);
  - each device's clock offset;
  - what kinds of records the evidence holds.
- **Findings** use plain labels: Conflict, Needs review, Not enough data, Checks passed.
  - Click a label (on a chip or on a finding) to show only that label; Ctrl+click adds a second one.
  - Filter by review decision or by check, or search the titles.
  - ↑/↓ (or j/k) move through the list.
- **Timeline** can be searched, device rows can be hidden, and "only events with findings" narrows it to the flagged events. The zoom stays put while you filter.
- **Shortcuts:** keys 1–7 switch pages, and `?` opens the glossary of terms and colours. Every page has its own link (`#findings`, `#money`, …), so reload and Back work.
Then click **Load demo evidence folder**.

`POST /api/ingest` with a `folder` only reads folders inside the evidence root: `data/` by default,
or `SR_EVIDENCE_ROOT`. A relative folder is taken from that root. Anything outside it, including
`..`, is refused with 403 before any file is hashed or logged.

`docker compose up` is provided but not yet tested (the Docker daemon was not running on the dev
machine). The backend image installs Tesseract (eng + hin) and ExifTool. Both ports are published
on 127.0.0.1 only: the API has no authentication, and the UI proxies `/api/*` to it.

## Hosting (Vercel + Render)

The site opens on the synthetic demo case. **Upload evidence** (top right) sends a folder to the
backend, which makes it a separate case: its own folder, database, custody ledger, exports and signing
keys under `var/uploads/UP-<random id>/`. The browser remembers the id and goes back to it on the next
visit; **Back to demo** and **Delete upload** are next to it. The random id is the only key to an upload,
and other visitors cannot see it.

A hosted copy is not offline: uploaded files sit on the hosting provider's disk. Use synthetic or test
data there, never real seized evidence. For real cases run it locally as above.

Both services deploy from a GitHub repository, so push this folder to one first.

1. **Backend on Render.** New > Blueprint, pick the repository; `render.yaml` builds `backend/Dockerfile`
   (with Tesseract and ExifTool). Set `SR_CORS_ORIGINS` to the Vercel URL once you have it. The
   settings it uses:

   | Variable | Hosted value | Meaning |
   |---|---|---|
   | `SR_CORS_ORIGINS` | `https://<app>.vercel.app` | origins allowed to call the API |
   | `SR_SEED_DEMO` | `1` | read the demo folder on start (the free disk is wiped on each deploy or restart) |
   | `SR_DEMO_READONLY` | `1` | the shared demo refuses reviews, reloads and seals |
   | `SR_UPLOAD_MAX_MB` / `SR_UPLOAD_MAX_FILES` | `100` / `2000` | per upload |
   | `SR_UPLOAD_TTL_H` | `24` | uploads are deleted after this many hours (`0` keeps them) |

   On the free plan the disk is ephemeral and the service sleeps when idle, so uploads vanish on a
   restart; the site then says so and falls back to the demo. Attach a Render disk at `/app/var` to keep them.
2. **Frontend on Vercel.** Import the repository, set Root Directory to `frontend`, and add the
   environment variable `NEXT_PUBLIC_API_URL=https://<your-service>.onrender.com`. The browser calls
   the backend directly, so uploads are not limited by Vercel's request size.

Uploads go one file per request (`PUT /api/uploads/{id}/files?path=...`, raw bytes, stored unchanged),
then `POST /api/uploads/{id}/ingest`. Paths that could leave the upload folder are refused. Every other
endpoint takes the case from the `X-SR-Case` header (or `?case=` for links), and defaults to the demo.

## Evaluation (`make eval`)
It ingests two synthetic cases from scratch into in-memory databases and prints:
- event ordering accuracy, against raw file times
- clock-skew error per device
- anchor-pair precision
- conflict precision / recall
- false-alarm rate on a clean control set
- abstention quality
- traceability coverage
- per-module finding precision

The cases are:
- `data/case_DEMO-01`, with the planted defects.
- `data/case_CONTROL-01`, written by `generate_case.py --control`. It is the same story with the
  same clock skews, but with every planted defect removed: no reordered reply, no deleted call,
  no edit after signing, no stripped EXIF and no OCR-degraded page. The WhatsApp-received photo
  stays, because a messaging-app re-encode is normal, and it must come out as REVIEW, not an
  alarm.

Full results are written to `var/eval/latest.json`. The exit code is 1 if traceability coverage
is below 100%. Nothing touches the app database.

## Research behind the upgrades
`reports/Forensic timeline upgrade research.md` (notes in `research_notes/`). Implemented from it:
- clock-model checks: Willassen 2008; Paxson 1998; Buchholz & Tjaden 2007; Vanini et al. 2024
- objects written after signing and the DocMDP permission check: Mladenov et al. CCS 2019;
  Mainka et al. NDSS 2021; Rohlmann et al. IEEE S&P 2021
- ledger head checkpoints: Schneier & Kelsey 1999; Crosby & Wallach 2009; RFC 9162
- exhibit inclusion proofs: RFC 9162 s.2.1 tree hashing and audit paths
- seeded clock-fault scenarios and the leave-one-out anchor check (no public ground truth exists
  for timeline tools: Breitinger, Studiawan & Hargreaves, SoK, DFRWS USA 2025)
- DST-ambiguous and skipped local times kept as both readings: Python `zoneinfo` fold (PEP 495)
- scatter-gather and time-respecting flows: temporal-motif work on transaction graphs; the trace
  is a taint-first upper bound because every taint rule is a convention (Möser, Böhme & Breuker 2014)
- digits-only second OCR reading of IMEIs; Devanagari digits read as ASCII: Tesseract documentation
- Section 63 clause mapping corrected. The s.63(2)(a)-(d) conditions are dealt with under
  s.63(4)(c), which is also where signature by the person in charge and an expert (Schedule
  Part A / Part B) is required.

Checked, no change needed:
- JPEG quality estimation from the quantisation tables was already there.
- The UNKNOWN zone width of ±14 h covers every real offset: UTC−12 to UTC+14 gives true UTC
  between −14 h and +12 h of the reading.

Not done yet. The report ranks these:
- robust Theil–Sen / Huber cross-check (the leave-one-out check covers the single wrong anchor)
- a constraint network over all timestamps (Dechter, Meiri & Pearl 1991), ranked first in
  `reports/Forensic timeline upgrade research 2.md`
- filename-counter vs capture-order check: the demo's own IMG_0407 was taken between 0401 and
  0402 in both cases, so it would be an unplanted lead; held until the generator is revised
- JPEG header signatures

The report marks citations its notes could not verify; check them before relying on them.

## Layout
- `backend/samay/db/schema.sql` — schema from the brief; `events.source_ref_id NOT NULL`.
- `backend/samay/db/store.py` — the only write path; `store_finding()` refuses uncited findings.
- `backend/samay/adapters/` — one file per exhibit type, registered in `adapters/__init__.py`.
- `backend/samay/patterns/` — pattern rules (one file per family), `thresholds.yaml`, `phrases.yaml`.
- `backend/samay/tz/resolver.py` — provenance class + interval width (never silent IST).
- `data/gen/generate_case.py` — seeded generator; exhibits in `data/case_DEMO-01/exhibits/`,
  `ground_truth.json` kept outside the exhibits folder.
- `frontend/` — Next.js 14 + vis-timeline. `/api/*` is proxied to the local API.

## Offline notes
- No HTTP clients in the backend. Next.js telemetry: `scripts/dev.ps1` sets
  `NEXT_TELEMETRY_DISABLED=1`; no Google fonts or CDN assets are used.
