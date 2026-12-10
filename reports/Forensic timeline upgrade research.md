# Published methods give Samay-Rekha a clear upgrade plan

The literature supports about 40 deterministic, explainable upgrades for Samay-Rekha. All of them fit an offline, CPU-only Python stack (numpy, networkx, hashlib, zoneinfo/tzdata, Tesseract). The most valuable are:

- **A seeded synthetic-scenario harness** that checks every other change against known ground truth.
- **A rebuilt BSA s.63 checklist.** The current one describes s.63(4)(c) wrongly.
- **Hypothesis testing in the clock solver.** It should consider offset, drift, step change and timezone error, using the time-anchor framing of Vanini et al. (2024).
- **Cheap ledger hardening.** Anchor the head hash outside the machine, sign it, and use Merkle inclusion proofs.
- **Time-respecting mule patterns** drawn from IBM's AMLworld typology.
- **Span-anchored extraction for the OCR and LLM pipeline.** The LLM only proposes values, and deterministic checks decide whether to accept them.

The quick-win tier takes roughly 15–20 developer-days. The JPEG/PDF structural work adds another 15–25 days. Some upgrades should wait: double-JPEG periodicity, PDF producer "coding style" and multi-layer laundering chains. They either cost a lot or are likely to fire on innocent files and accounts.

The research behind this report was cut short by tool rate limits. Every reference that the notes took from memory rather than retrieved is marked **[unverified]** below, and each needs a DOI check before it appears in anything a court will read.

## Clock solving should test competing hypotheses, not fit one offset

The work closest to Samay-Rekha's anchor design is **Vanini, Hargreaves, van Beek & Breitinger (DFRWS USA 2024)**. It defines time anchors, anchoring and non-anchoring events, and "time anomalies", and uses them to decide whether a clock was correct and to estimate its skew ([DFRWS](https://dfrws.org/?p=11932)). **Willassen (2008)** adds the idea of testing a set of clock-adjustment histories against stored timestamps. Some of his consistency tests need no external anchor at all ([Springer](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7)).

The 2025 SoK (a systematisation-of-knowledge survey) treats skew, drift and timezone as separate error classes. It notes that timezone errors are **"hours instead of seconds"**, and it lists explicit uncertainty reasoning as an open research gap ([SoK, arXiv 2504.18131](https://arxiv.org/html/2504.18131v1)). Real clocks misbehave often. **Buchholz & Tjaden** found more than a quarter of about 8,000 hosts were off by more than 10 s, and some behaviour fit no clock model ([DFRWS](https://dfrws.org/presentation/a-brief-study-of-time/)). **Paxson (1998)** showed that rate skew and step adjustments are common enough to cause large errors even under NTP ([PDF](https://www.eecis.udel.edu/~mills/fractal/p11-paxson.pdf)).

The concrete upgrades follow from this:

- **Drift gate.** Fit two models: M1 is an offset only, and M2 adds a drift rate. Accept M2 only if all of these hold:
  - there are at least 4 anchors;
  - the estimated drift over the anchor span exceeds twice the median anchor noise;
  - a nested F-test gives p < 0.01, or ΔBIC > 6.
  - If the drift rate exceeds 200 ppm, report a probable step change instead of drift. The 200 ppm ceiling is an engineering assumption: the notes found no published drift-rate data for phones or DVRs.
- **Step-change detector.** Find the best split point by BIC and report the step's location as an interval between the two anchors that bracket it.
- **Timezone snapping.** If the solved offset sits within 2σ of exactly one real IANA UTC offset (including +5:30 and +5:45), and σ < 10 min, report it as "timezone mis-set, plus residual skew".
- **DST detector.** Check whether a ±1 h step brackets a real transition in the offline tz database. Widen intervals for ambiguous fall-back hours, and flag times that fall in a spring-forward gap.
- **Robust fitting.** Replace ad-hoc outlier dropping with Theil–Sen [unverified], Huber IRLS, and a deterministic "RANSAC" that tries every candidate exhaustively instead of sampling at random. Report each excluded anchor and the reason.
- **One-sided anchors.** For anchors whose delay can only be positive (EXIF capture to WhatsApp send, transaction to bank SMS), **Moon, Skelly & Towsley's (1999)** lower-envelope fit is less biased than least squares ([UMass TR 98-43](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)). It can be solved exactly with a convex hull, without an LP library.
- **CCTV/DVR offsets.** NIST IR 8161 ([NIST](https://nvlpubs.nist.gov/nistpubs/ir/2016/NIST.IR.8161.pdf)) and SWGDE 17-V-002 ([SWGDE](https://www.swgde.org/documents/published-complete-listing/17-v-002-swgde-best-practices-for-data-acquisition-from-digital-video-recorders/)) support recording an examiner-measured DVR offset as a high-weight anchor. Check NIST's sign convention first; the PDF could not be read.

The ordering upgrades are also deterministic:

- **Allen's 13 interval relations** in place of a binary ordered/overlaps result. Allen 1983 is [unverified]; the W3C OWL-Time ontology builds on these relations ([W3C](https://www.w3.org/TR/2017/CR-owl-time-20170606/)).
- **Constraint propagation.** Treat the YAML conflict rules as difference constraints and solve them with Bellman-Ford. Run to a fixpoint. An empty interval is a proven contradiction, and the report names the violating constraint cycle. This follows Gladyshev & Patel's witness-constrained reconstruction ([via arXiv 1302.2308](https://arxiv.org/abs/1302.2308)).
- **Rowid/sequence anomaly check.** Use monotone counters such as database row IDs to detect clock changes with no external anchor at all.
- **Derived events with provenance.** Rules can produce higher-level events that keep links to the raw events they came from, as in **Hargreaves & Patterson (2012)** ([Oxford](https://www.cs.ox.ac.uk/publications/publication12425-abstract.html)).

One sanity check is due. Zdziarski puts the uncertainty of a local time with no known timezone at about ±26 h ([blog](https://www.zdziarski.com/blog/?p=2686)). Samay-Rekha's ±14 h UNKNOWN bound is safe only if it is applied asymmetrically or conservatively, so that it covers the full UTC−12 to UTC+14 range.

The field has **no standard ground-truth benchmark**; the SoK names this as a gap. The highest-leverage item is therefore a seeded generator that follows Vanini et al.'s approach of comparing correct and skewed runs of the same actions. It would inject known offsets, drift, steps, timezone and DST faults, one-sided lags and 0–30% outlier anchors. It would then score:

- offset recovery;
- interval coverage (target ≥ 95%);
- interval sharpness;
- "certainly before" precision (it must be 100%);
- hypothesis accuracy;
- whether refusals fire exactly when they should.

## JPEG and PDF checks should explain what changed, not judge it

For JPEG, the anchor reference is **Kee, Johnson & Farid (2011, IEEE TIFS)**. They built a camera signature from quantisation tables, Huffman tables, thumbnail parameters and EXIF layout, validated on **1.3 million images from 773 camera and phone models** ([PDF](https://farid.berkeley.edu/downloads/publications/tifs11a.pdf)). Extending the existing quantisation-table check into a full header hash is the core upgrade. The hash would add DHT tables, baseline or progressive mode, chroma subsampling, restart interval, APP-segment order, EXIF tag order and thumbnail size.

Cheaper companions:

- **IJG quality estimation** from DQT (about 0.5 day).
- **Container checks:** bytes after EOI, extra SOI/EOI pairs validated against the MPF index, segment lengths that do not tile the file (under 1 day).
- **Thumbnail-versus-image comparison.** Kee & Farid's SPIE 2010 thumbnail work is the basis; the title is [unverified] but the [PDF](https://farid.berkeley.edu/downloads/publications/spie10a.pdf) was seen.
- **Platform fingerprint rules.** Turn **Giudice et al.'s (ICIAP 2017)** social-network features into explicit per-platform rules. Their decision-tree classifiers reached 96% platform accuracy on 2,720 images ([arXiv 1610.06347](https://arxiv.org/pdf/1610.06347)). Rules must be versioned and dated, because platform pipelines change.

The main caution is about verdicts. Recompression is the normal state of any shared photo. An unknown signature must therefore be INCONCLUSIVE, an editor's Software tag is "re-saved by X" (REVIEW), and a double-JPEG result is a provenance hint, never a tampering verdict. A deterministic double-JPEG test would draw on Popescu & Farid 2004 [unverified], Lukáš & Fridrich 2003 ([record](https://micrological.appspot.com/static/cl/bibliography/abstract/lukavs2003epq.html)) and Bianchi & Piva 2012 [unverified]. It needs a DCT-coefficient decoder, which takes 4–7 days, or about 1 day with `jpegio`. It belongs in the deferred tier.

For PDF, the Ruhr-Uni Bochum attack papers show that a valid /ByteRange is not enough:

- **CCS 2019.** Universal signature forgery, incremental saving and signature wrapping attacks; **21 of 22 viewers were vulnerable** ([paper](https://pdf-insecurity.org/download/paper-pdf-signatures-ccs2019.pdf)).
- **NDSS 2021 shadow attacks.** Well-formed incremental updates hide or replace content after signing; **16 of 29 viewers were vulnerable** ([paper](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)).
- **IEEE S&P 2021 certification attacks.** Evil Annotation and Sneaky Signature changed certified content in 15 of 26 and in 8 viewers respectively ([CASA PDF](https://casa.rub.de/fileadmin/img/Publikationen_PDFs/2021_Breaking_the_Specification_PDF_Certification_Publication_ClusterofExcellence_CASA_Bochum.pdf)).

The deterministic answer is a **per-revision object diff**. For each signature, list every object added or redefined after the revision it covers, and classify each one. Expected additions such as DSS/VRI entries, timestamps and later signers' fields are whitelisted. Changes to page content, fonts or XObjects, and new visible annotations, escalate. Next comes checking that change list against the DocMDP P level (1, 2 or 3). The cheapest pieces are stricter ByteRange rules: it starts at 0, the gap holds exactly one hex /Contents value, and there are no overlaps. These ship alongside xref, /Prev and `endobj` integrity checks.

A per-revision text diff turns all of this into a plain sentence an investigating officer can read, such as "Amount: 100" in the signed revision becoming "Amount: 1,000,000". The notes derived the detector rules from the papers' abstracts and attack descriptions, not from the authors' own PDF-Detector rule text, so check them against the papers. Producer "coding-style" forensics (Adhatarao & Lauradoux 2022 [unverified]) is deferred.

## Mule patterns gain precision once they respect time order

**Altman et al. (NeurIPS 2023, IBM AMLworld)** give an eight-pattern vocabulary: fan-in, fan-out, gather-scatter, scatter-gather, cycle, random chain, bipartite and stack ([arXiv 2306.16424](https://arxiv.org/html/2306.16424v1)). Samay-Rekha covers three of them. The paper sets no time constraints and only a k ≥ 2 degree bound, so the precision has to come from temporal-motif logic. In the δ-temporal motifs of Paranjape, Benson & Leskovec (WSDM 2017 [unverified]; [arXiv](https://arxiv.org/abs/1612.09259)), edges must occur in order and inside a fixed time window.

The upgrades in priority order:

1. **Time-respecting cycles.** Edges in order (t1 < … < tk), all within Δ (for example 72 h), with amount decay of at most 20% per hop. Static cycles fire on any salary or refund pair; this does not.
2. **Scatter-gather (smurf) motif.** k ≥ 3 intermediaries, each forwarding to the same destination after receiving from the same source, within 48 h, with at least 80% of the money arriving. The time-window-plus-threshold approach follows **Starnini et al. (ECML PKDD 2021)** ([ISI PDF](https://www.isi.it/wp-content/uploads/2024/01/smurf-based-anti-money-laundering-in-time-evolving-transaction-networks_Starnini2021_Chapter_Smurf-BasedAnti-moneyLaunderin.pdf)).
3. **Gather-scatter hubs and windowed flow-through ratios** (out/in ≥ 0.9).
4. **Dormancy-then-burst**, a mule red flag reported in secondary sources ([Tribune](https://www.tribuneindia.com/news/business/explainer-what-are-mule-accounts)). It must not fire when statement coverage starts inside the dormancy window.
5. **Regulator-anchored structuring.** Add an aggregation rule on top of the existing ₹50,000 per-day band: cash that sums to **₹10 lakh within a month** mirrors the PML Rules' "integrally connected" cash-reporting rule ([RBI](https://website.rbi.org.in/documents/87730/39016390/2EFSCTR_271109.pdf)). The Rule 114B ₹50,000 figure is confirmed only by secondary sources ([BankBazaar](https://bankbazaar.com/pan-card/rule-114b.html)). Income-tax rule numbers may have changed after 2025 ([Income Tax Dept](https://www.incometaxindia.gov.in/w/rule-159-1)).

Every pattern hit should cite its transaction IDs and parameter values. Hits should be suppressed or annotated when a statement's running balance does not reconcile. All thresholds are starting defaults, not values from the literature; tune them against an AMLworld subset, which is a one-time manual download. RBIH's 19 mule patterns and FIU-IND's advisory text were not retrieved ([Business Standard](https://www.business-standard.com/finance/news/rbi-innovation-hub-develops-mulehunter-ai-to-combat-mule-account-frauds-124120601042_1.html)).

## The custody ledger needs an anchor the attacker cannot reach

A plain SHA-256 chain catches in-place edits. It does not catch **truncating the tail or rebuilding the whole chain**. The fixes come from four lines of work:

- **Schneier & Kelsey (1999):** forward-evolving MAC keys ([Schneier.com](https://www.schneier.com/academic/archives/1999/05/secure_audit_logs_to.html)).
- **Ma & Tsudik:** forward-secure aggregate authentication ([ePrint 2008/185](https://eprint.iacr.org/2008/185)).
- **Crosby & Wallach (USENIX Security 2009):** Merkle "history trees" with logarithmic proofs ([USENIX](https://www.usenix.org/conference/usenixsecurity09/technical-sessions/presentation/efficient-data-structures-tamper-evident)).
- **RFC 9162:** signed tree heads, 0x00/0x01 domain-separated hashing, and inclusion and consistency proofs ([RFC 9162](https://www.rfc-editor.org/rfc/rfc9162.html)).

The details of the three papers' constructions come from abstracts plus prior knowledge.

In priority order:

1. **Head-hash checkpoints** printed on the paper custody form, with a `--expect-head count:hash` option in the verifier (0.5 day).
2. **Canonical JSON with versioned, domain-separated row hashes** (0.5 day).
3. **Offline Ed25519 signed heads** (0.5–1 day). This needs `cryptography` or PyNaCl; HMAC with a second custodian is the weaker stdlib-only fallback.
4. **Merkle inclusion proofs** (1.5–2 days). A court or the defence can then verify one exhibit without seeing other cases' entries.
5. **A forward-evolving keyed chain** (1 day).

RFC 3161 timestamping needs a network, so it can only be an optional add-on.

## OCR, the LLM and the s.63 certificate share one rule: quote, never infer

**The s.63 mapping has a real defect.** Section 63(4)(c) is the limb that covers the s.63(2)(a)–(d) conditions. The dual signature by a person in charge **and** an expert attaches to that limb, and the whole certificate is stated "to the best of the knowledge and belief" of the signatory ([AdvocateKhoj s.63](https://www.advocatekhoj.com/library/bareacts/bharatiyaaakshya2023/63.php)). The checklist should be re-keyed to that structure:

- 63(4)(a) and 63(4)(b), with a picker for the 63(3) production mode (standalone, system, network, resource or intermediary/cloud);
- 63(4)(c), containing s.63(2)(a) split into its four sub-conditions, plus (b), (c) and (d);
- a reminder that a certificate is needed "at each instance" the record is submitted.

The Schedule's Parts A and B both ask for hash values, with **SHA1, SHA256, MD5 or Other** as options and an attached hash report ([Schedule](https://www.advocatekhoj.com/library/bareacts/bharatiyaaakshya2023/b.php)). In **Pune Bar Assn. v. Union of India (SC, 22 May 2026)** the Supreme Court upheld s.63(4) and called the hash an "electronic fingerprint". It left open who qualifies as the Part B expert ([LiveLaw](https://www.livelaw.in/top-stories/supreme-court-rejects-challenge-to-s634-bsa-mandating-hash-value-disclosure-for-electronic-evidence-535950); [Verdictum](https://www.verdictum.in/supreme-court/qualification-section-39-bsa-not-restricted-section-79a-it-act-examiners-forensics-sign-part-b-certificate-1614860)).

The tool should generate a SHA-256-primary hash report and pre-fill device details labelled "extracted, not attested". It should leave lawful control, regular use, proper operation and the signatures as REQUIRES-SIGNATORY. The statute text was checked against a bare-act site, not the Gazette. The passage in Arjun Panditrao ([SC PDF](https://api.sci.gov.in/supremecourt/2017/39058/39058_2017_34_1501_22897_Judgement_14-Jul-2020.pdf)) on when a certificate may be produced late has not been checked.

For OCR, Tesseract's own guidance covers the basics: 300 dpi or more, deskew, crop dark borders, a 10 px pad, and since version 5.0 the Adaptive Otsu and Sauvola binarisers ([Tesseract docs](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html)). That supports a **logged, hashed preprocessing ladder**. On Hindi, one synthetic benchmark reports **2.25% CER** ([RoundTripOCR](https://arxiv.org/pdf/2412.15248)). On low-quality Nepali scans, preprocessing raised accuracy from 38% to 51% ([Zenodo](https://zenodo.org/records/4361896)). No benchmark exists for mixed English–Hindi police forms, so a local hand-transcribed test set is needed.

The digit and LLM rules:

- **Re-OCR digit regions** with a single-line page segmentation mode, a digit whitelist and dictionaries off. Accept a value only if all variants agree.
- **Never auto-correct confusable glyphs.** Hold a fixed confusion table (O/0, l/1, S/5, ० vs 0 and so on). Flagged fields list every Luhn-valid candidate and choose none.

For the LLM, **AIS attribution** (Rashkin et al., Computational Linguistics 2023) requires that every output be supported by an identified source ([ACL Anthology](https://aclanthology.org/2023.cl-4.2/)). Making that operational:

- **Span anchoring.** The LLM returns a value and a line ID. Exactly one exact match on that line means ACCEPT; no match means CANNOT-DETERMINE; several matches means AMBIGUOUS.
- **Bilingual label adjacency.** A value counts only if it sits next to a label such as दिनांक/Date.
- **Normalisation only by reversible, logged transforms**, with the raw OCR text always shown as the evidence.
- **Regex and checksum only for dates, times and IMEIs.**
- **A determinism record** of model digest, seed, schema hash and prompt hash.

Outlines-style constrained decoding (Willard & Louf 2023 [unverified]) controls the output format, not whether it is true. SelfCheckGPT [unverified] needs sampling, which conflicts with running at temperature 0, so it is excluded.

## Priority matrix

| Tier | Upgrade | Basis | Effort |
|---|---|---|---|
| 1: do first | Synthetic scenario harness and metrics | Vanini 2024; SoK 2025 | 2–3 d |
| 1 | Re-key s.63 checklist; hash report; pre-fill boundary | BSA s.63 and Schedule; Pune Bar Assn. | 1.5–2 d |
| 1 | Ledger head checkpoints, canonical JSON, Ed25519 heads | RFC 9162; Crosby–Wallach | 1.5–2 d |
| 1 | Drift gate, robust fit, step detection, timezone snapping | Paxson; Schatz; Willassen; SoK | 3.5–4 d |
| 1 | Digit re-OCR, confusion flags, span anchoring, label adjacency, determinism log | Tesseract docs; AIS | 3.5–4 d |
| 1 | Temporal cycle, scatter-gather, flow-through, ₹10 lakh/month aggregation | AMLworld; Starnini; PML Rules | 3–3.5 d |
| 2: next | Constraint propagation, Allen relations, DST/ambiguous-time handling, rowid anomalies | Gladyshev & Patel; OWL-Time; Vanini | 4–5 d |
| 2 | PDF ByteRange/xref integrity, per-revision diff, DocMDP, revision text diff | CCS 2019; NDSS 2021; S&P 2021 | 8–13 d |
| 2 | JPEG header signature, quality estimate, container checks, EXIF rules, thumbnail check | Kee et al. 2011; Kee & Farid 2010 | 6–10 d |
| 2 | Merkle inclusion proofs, forward-evolving MAC chain, one-sided lower-envelope fit, DVR offset anchor | RFC 9162; Schneier–Kelsey; Moon 1999; NIST IR 8161 | 4.5–5.5 d |
| 3: defer | Double-JPEG test, shadow-attack heuristics, producer coding style, layering chains, platform rule maintenance | Popescu & Farid [unverified]; NDSS 2021; Adhatarao [unverified]; Altman | 15+ d; higher false-alarm risk |

## Conclusion

The papers agree on one design principle that fits Samay-Rekha's constraints: **report the set of explanations the evidence cannot rule out, together with the evidence that ruled out the rest**. That principle shows up in Willassen's surviving clock hypotheses, in Bochum's "objects changed after signature" lists, in AIS-style span attribution, and in the statute's separation between what a tool can compute and what a signatory must attest. It is stronger in court than any single best-fit number. It also lets the tool decline openly with INSUFFICIENT_DATA, CANNOT-DETERMINE or REQUIRES-SIGNATORY.

The biggest weakness is validation, not methods. No public ground truth exists for skewed multi-device timelines, Hindi seizure memos or Indian mule graphs. The synthetic harness, plus small locally collected device and app samples that record their OS and app versions, is what will make the rest of the plan defensible. Several thresholds (200 ppm, OCR confidence 80, Δ windows) are placeholders until that harness is in place.
