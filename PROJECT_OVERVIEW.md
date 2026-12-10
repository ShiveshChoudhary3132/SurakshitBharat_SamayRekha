# Samay-Rekha — project overview

> **Samay-Rekha** ("time-line") is an offline forensic tool for Indian cyber-crime investigators.
> Give it a folder of seized digital evidence and it builds **one timeline you can check back to
> the sources**. Every event and every finding points back to the exact line, row or byte it came
> from. At the end it produces a **draft** BSA 2023 Section 63 certificate for a qualified person
> to sign.

- Runs on an ordinary laptop: no cloud, no GPU, no paid services, no internet.
- Deterministic: the same evidence always gives the same result.
- Every result is a **lead for a person to check** or a stated **"cannot determine"**. Amber means
  *verify*; nothing is ever shown in green.
- All the data in this repo is synthetic.

---

## 1. The problem it solves

A typical fraud case has evidence from many devices, and each one keeps time differently:

```
  Handset   WhatsApp export   "07/11/26, 11:37"      no time zone, clock +3 m 10 s fast
  DVR       CCTV log          "07-11-2026 15:24:10"  zone never set, clock 14 m 22 s slow
  Camera    photo EXIF        "2026:11:07 15:42:02"  no time zone
  Telco     call records      "2026-11-07T06:21Z"    UTC, reference clock
  Bank      statement PDF     "07-11-2026 10:07:41"  bank server clock
```

Put them on one axis naively and the order of events is wrong. A court also needs to know:

- where each fact came from;
- that nothing was changed after seizure;
- how sure the tool is.

---

## 2. Big picture

```
 ┌──────────────────────┐
 │ Seized evidence      │  chats, call logs, SMS, file list, DVR log, photos,
 │ folder               │  CDR, bank statement PDFs, scanned seizure memo
 └──────────┬───────────┘
            │ 1. hash every file (SHA-256) and log it in the custody ledger FIRST
            ▼
 ┌──────────────────────┐      each event keeps: raw string, UTC interval,
 │ Readers (adapters)   │ ───▶ provenance class, and a SourceRef
 │ one per file type    │      (file hash + exact locator)
 └──────────┬───────────┘
            ▼
 ┌──────────────────────┐
 │ Time model           │  time zones, DST, intervals (never a single point)
 └──────────┬───────────┘
            ▼
 ┌──────────────────────┐
 │ Clock-skew solver    │  anchor pairs → offset per device → corrected intervals
 └──────────┬───────────┘
            ▼
 ┌──────────┴──────────┬───────────────────┬────────────────────┐
 ▼                     ▼                   ▼                    ▼
 Rule bank        Pramaan-Check        Dhan-Jaal            Seizure memo
 (time logic)     (file structure)     (money trail)        (OCR + IMEI)
 └──────────┬──────────┴───────────────────┴────────────────────┘
            ▼
 ┌──────────────────────┐
 │ Findings             │  CONFLICT / REVIEW / INSUFFICIENT_DATA / HIGH,
 │ (each cites rows)    │  never without a citation
 └──────────┬───────────┘
            ▼
 ┌──────────────────────┐      Accept / Reject / Correct / Dismiss
 │ Human review         │ ───▶ every decision is a ledger entry; the analysis
 └──────────┬───────────┘      re-runs and shows what changed
            ▼
 ┌──────────────────────┐
 │ Section 63 export    │  checklist, draft certificates, timeline PDF,
 │ (Sakshya-Setu)       │  ledger, standalone verifier, in one zip
 └──────────────────────┘
```

---

## 3. How an investigator uses it

```
  ┌─────────┐   ┌──────────┐   ┌──────────┐   ┌─────────┐   ┌────────┐   ┌─────────┐   ┌────────┐
  │ 1 Load  │──▶│2 Timeline│──▶│3 Findings│──▶│4 Money  │──▶│5 Clocks│──▶│6 Ledger │──▶│7 Export│
  └─────────┘   └──────────┘   └──────────┘   └─────────┘   └────────┘   └─────────┘   └────────┘
```

| Step | Tab | What you do |
|---|---|---|
| 1 | *Re-ingest demo folder* | Load the evidence folder. Every file is hashed and logged before it is read. |
| 2 | **Timeline** | See every device on one corrected time axis. Click an event to open the exact source line. |
| 3 | **Findings** | Work through the contradictions and leads. Accept, dismiss (with a reason) or correct. |
| 4 | **Money trail** | Look at the money graph and the pattern flags; *Trace* follows the victim's money layer by layer. |
| 5 | **Clocks & anchors** | See how far off each clock was, the event pairs that prove it, and whether the clock drifted, jumped or was set to another zone. |
| 6 | **Custody ledger** | Verify the ledger, note the head in the case diary, sign a seal, record the seizure time. |
| 7 | **Section 63 export** | Get a checklist per exhibit and the export bundle with its standalone verifier. |

---

## 4. Features and techniques

### 4.1 Traceability (the core rule)

```
   Event "Arjun Mehra: Thank you"  ──SourceRef──▶  WA_chat_export.txt
                                                   sha256 4f1c…  locator row:57
                                                   ▲
   Click in the UI  ──────────────────────────────┘  opens that exact line, highlighted
```

- The database **refuses** an event without a SourceRef, and a finding with no cited rows.
- Locators include `row:N`, `page:P/table:T/row:R`, `bytes:A-B` and `ocr:page:P/line:L`. A scanned
  memo also shows the strip of the scan the text came from.
- The eval fails if fewer than 100% of locators open the exact raw text they claim.
- Each reader is self-contained: delete one and only its events disappear.

### 4.2 Time model

Times are **UTC intervals**. How wide an interval is depends on how much the file says about its
own time zone:

```
  provenance class      shown as                width of interval
  ─────────────────     ───────────────────     ─────────────────────────────
  UTC_EXPLICIT          solid "UTC declared"    resolution only
  OFFSET_EXPLICIT       solid                   resolution only
  TZ_INFERRED           amber "verify"          ± 1 h
  NAIVE_ASSUMED_IST     amber "ASSUMED IST"     ± 2 h until clocks are solved
  UNKNOWN               red                     ± 14 h (covers UTC-12 … UTC+14)
```

- A time is **never silently converted to IST**: an assumption is shown as an assumption.
- **DST** (Python `zoneinfo` fold): a local time that happens twice keeps *both* readings, and a
  skipped time is flagged (TZ-001).

### 4.3 Clock-skew correction

```
  Anchor pair = two records of the same moment, one of them on a trusted clock

   handset SMS "Rs.50,000 debited"  ◀──── same transfer ────▶  bank statement row
   handset call log 10:00:22        ◀──── same call ────────▶  operator CDR (UTC)
   photo EXIF                       ◀──── same file (hash) ─▶  WhatsApp attachment
   DVR motion "SR-CORR-0402"        ◀──── same scene ───────▶  photo of the DVR screen

                          │  measured gaps, minus a known one-sided delay
                          ▼  (an SMS arrives 0–5 s after posting, etc.)
          weighted least squares  ──▶  offset ± σ for each device
                          │
                          ▼
          model checks: does a single constant offset really fit?
            ├─ drift      offset + rate        (BIC gain > 6)
            ├─ reset      two offsets          (a jump)
            ├─ zone       whole quarter-hours  (clock set to another time zone)
            └─ bad anchor leave-one-out, z > 3.5
          the best explanation is reported, the runner-up named
```

- Ambiguous anchors are **refused**: a forwarded SMS, or two calls to the same number with
  similar durations.
- Demo result: handset +189.5 s, camera +189.5 s, DVR −862.5 s; error 0.5 s against the planted
  skews.
- Scored on 1,000 seeded fault scenarios (drift 90%, reset 99%, zone 97%, bad anchor 100%;
  0.5% false alarms on healthy clocks).

### 4.4 Rule bank (YAML, one test per rule)

| Family | Example rule |
|---|---|
| causality | CAUS-001: a reply timestamped before the message it answers |
| ordering | ORD-001: the DVR log goes backwards; ORD-002/003: a file or WhatsApp copy dated before the photo was taken |
| gaps | GAP-001/002: a call in the operator records but missing from the handset (deleted) |
| metadata | META-001/002: EXIF dates missing or contradicting |
| custody | CUST-001: activity on a device after its recorded seizure |
| timezone | TZ-001: a local time that does not exist (DST spring-forward) |

Rules fire only if they hold **at both edges of every interval**, so clock uncertainty alone can
never set one off.

### 4.5 Pramaan-Check: structural tamper checks

```
  JPEG                                     PDF
  ────                                     ───
  quantisation tables → quality            revisions (incremental updates)
  segment markers                          signature /ByteRange covers the whole file?
  EXIF dates and dimensions                DocInfo vs XMP metadata
  messaging-app re-encode fingerprint      text of signed version vs now
  EXIF thumbnail vs main image             objects added after signing (+ DocMDP level)
                                           shadow-attack traces (NDSS 2021)
```

Verdicts are *Consistent*, *Anomalous* or *Inconclusive*. There is **no deepfake or AI-generation
detection**: only checks of file structure that a person can repeat.

### 4.6 Seizure memo (OCR)

```
  scanned memo PDF ──Tesseract eng+hin──▶ lines + boxes ──▶ SEIZURE event (amber: no zone)
                                             │
                                             └─▶ IMEI ─ Luhn check digit ─┬─ ok
                                                                          └─ fails → list valid
                                                   2nd reading, digits only    one-swap candidates,
                                                   (they must agree)           choose none (REVIEW)
```

- Devanagari digits are converted to ASCII; nothing else is "corrected".
- Optional **local** LLM (Ollama, off by default): it copies descriptive fields only, and a value
  is kept only if it appears word for word in the OCR text. *It phrases; it never concludes.*

### 4.7 Dhan-Jaal: the money trail

```
   victim CUBK ..4821 ──₹3,00,000──▶ NGCB ..7310 ──₹2,82,000──▶ DPBK ..0963 ──┬─▶ ORBK ..1187
        (layer 0)                     (layer 1)                  (layer 2)    ├─▶ PLMB ..2290
                                          ▲                                   ├─▶ KVRB ..3345
                                          └────── ₹20,000 back (cycle) ───────┴─▶ KVRB ..4418
                                                                               (layer 3)
```

- Three statement layouts are parsed, and running balances are reconciled. A statement that
  fails is marked "unreliable" and its arrows are drawn dashed.
- Accounts are matched across statements by bank code + last 4 digits + holder name. If the
  names disagree, the accounts are kept apart.
- Pattern flags (all REVIEW, all time-respecting):

```
   pass-through   in ──▶ [A] ──▶ out within 4 min, ≥ 90% of it
   fan-in         ≥3 ──▶ [A]
   fan-out              [A] ──▶ ≥3
   structuring          [A] ──▶ several just under ₹50,000
   cycle          A ──▶ B ──▶ C ──▶ A, in time order
   scatter-gather S ──▶ {M1,M2,M3} ──▶ T
   gather-scatter {≥3} ──▶ [A] ──▶ {≥3}
```

- **Trace** gives each hop a range [at least, at most]:
  - *at most*: everything traced that could have arrived before the payment;
  - *at least*: the **lowest intermediate balance rule (LIBR)**, the rule courts use. Traced money
    can never exceed the printed running balance.

### 4.8 Custody and integrity

```
  entry 1 ──▶ entry 2 ──▶ entry 3 ──▶ … ──▶ head N:HASH   (hash chain: editing any entry breaks it)
                                             │
            write the head in the case diary ┤  catches a chain that was cut short or rebuilt
                                             │
   seal: sign (size, Merkle root) with the   ┘  Ed25519 + C2SP checkpoint; a later ledger must
         officer's own key                      extend it (RFC 9162 consistency proof)

  exhibits ──▶ Merkle tree ──▶ root recorded in the ledger at export
                  └─ "verify_ledger.py --exhibit IMG_0401.jpg": proves one exhibit belongs to
                     the certified set without the others
```

Seals are integrity evidence enclosed with the hash report. They are **not** IT Act electronic
signatures.

### 4.9 Section 63 export (Sakshya-Setu)

```
   checklist per exhibit ── PASS / FAIL / CANNOT-DETERMINE, each citing its clause
          │
          ▼
   export.zip
   ├── timeline.pdf              events, clocks, findings, reviewer decisions
   ├── section63_draft.pdf       draft Part A / Part B certificates, hash report
   ├── section63_checklist.json
   ├── ledger.jsonl              the custody ledger
   ├── evidence_tree.json        Merkle tree with one inclusion proof per exhibit
   ├── manifest.json             SHA-256 of every file in the bundle
   └── verify_ledger.py          Python standard library only → VERIFIED / FAILED
```

- Device particulars, manner of extraction, regular use and signature are **always**
  CANNOT-DETERMINE: those are for a person to supply.
- Export is **refused** while the ledger or any evidence file fails verification.
- It is a **draft for a signatory, not a legal opinion**.

### 4.10 Review, and how findings are worded

```
  Reject / Correct / Revert ──▶ ledger entry ──▶ whole analysis re-runs ──▶ diff:
                                                   events moved, clock changes,
                                                   findings added or removed
```

| Status | Strength (Casey scale vocabulary, capped at C4) |
|---|---|
| CONFLICT | C1: the record as printed disagrees with other evidence |
| REVIEW | C3: possible; a person checks it against the original |
| INSUFFICIENT_DATA | not graded: nothing to test it against |
| HIGH | C4: probable, on the structural checks only |

A test fails if any finding says things like "proves", "authentic" or a bare "consistent with"
(ENFSI 2015 and UK FSR reporting guidance).

---

## 5. Evaluation (`make eval`)

Two synthetic cases are ingested from scratch: **DEMO-01**, with planted defects, and
**CONTROL-01**, the same story with every defect removed.

| Measure | Result |
|---|---|
| event order the tool commits to | 99.98% correct |
| clock-skew error | 0.5 s mean |
| anchor precision | 100% (30/30) |
| conflict precision / recall | 100% / 100% |
| false alarms on the clean case | 0 / 19 exhibits |
| correct refusals | 10 / 10 |
| traceability | 100% (the run fails otherwise) |
| per-module finding precision | 100% |
| run time / memory | about 6 s, 56 MB, no network |

---

## 6. Tech stack

```
  Frontend   Next.js 14 · vis-timeline · SVG money graph
  API        FastAPI (localhost only)
  Core       Python 3.12 · SQLite · pandas · dateutil/zoneinfo · numpy · networkx · rapidfuzz
  Files      pikepdf · pypdf · pdfplumber/camelot · Pillow · ExifTool · Tesseract (eng+hin)
  Output     reportlab PDFs · deterministic zip · stdlib-only verifier
```

## 7. Deliberately out of scope

- deepfake or AI-generated media detection
- anything geographic from the operator's records (towers, maps, SIM↔IMEI graphs)
- cloud or hosted models
- legal opinions: the tool drafts, and a person signs

## 8. Research behind it

Two literature reviews, in `reports/` with notes in `research_notes/`:

- **clocks:** Willassen 2008; Paxson 1998; Moon et al. 1999; Dechter, Meiri & Pearl 1991
- **PDF attacks:** Mladenov 2019; Mainka 2021; Rohlmann 2021
- **logs:** RFC 9162; C2SP; RFC 8032
- **money tracing:** Möser 2014; Anderson 2018; Altman 2023 (AMLworld)
- **reporting:** ENFSI 2015; UK FSR; Casey 2002/2020
- **Indian context:** I4C/NCRP layering; BSA 2023 s.63
