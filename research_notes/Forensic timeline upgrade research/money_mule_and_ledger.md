# Money-mule / laundering pattern detection and tamper-evident audit logs: upgrade research for an offline Python prototype

Scope: (a) deterministic, explainable laundering/mule pattern detection on bank-statement transaction graphs; (b) cheap upgrades to an existing SQLite SHA-256 hash-chained custody ledger. Constraints: offline, CPU-only, deterministic, plain Python (networkx, hashlib), no ML.

Note on verification: sources marked "[fetched]" had their content retrieved this session. Sources marked "[search-confirmed]" were confirmed by search results/abstracts only. Sources marked "[not retrieved]" are well-known references cited from prior knowledge. The report writer should treat those as needing a citation check.

## Mule/AML patterns: which deterministic typologies, temporal constraints and thresholds to add

### Takeaway
The IBM AMLworld paper (Altman et al., NeurIPS 2023) gives a standard 8-pattern vocabulary: fan-in, fan-out, gather-scatter, scatter-gather, simple cycle, random walk, bipartite and stack. The prototype covers only fan-in, fan-out and cycle. Gather-scatter, scatter-gather, bipartite/stack layering and "random" (a non-returning chain) are all deterministic subgraph checks it can add. Every multi-hop pattern should be made time-respecting, with ordered timestamps and a max delta-t window, to cut false alarms. Regulator sources (RBI/RBIH, FIU-IND, FATF) add account-level behavioural flags: dormancy-then-burst and rapid in/out. India's cash thresholds (PML Rules CTR ₹10 lakh with aggregation of "integrally connected" cash in a month; ₹50,000/day PAN quoting for cash deposits) are the anchors for structuring rules.

### Cited Findings
- **Altman, Blanuša, von Niederhäusern, Egressy, Anghel, Atasu (2023), "Realistic Synthetic Financial Transactions for Anti-Money Laundering Models", NeurIPS 36, Datasets & Benchmarks track, pp. 29851–29874; arXiv:2306.16424.** — [NeurIPS proceedings](https://proceedings.neurips.cc/paper_files/paper/2023/hash/5f38404edff6f3f642d6fa5892479c42-Abstract.html); [arXiv](https://arxiv.org/abs/2306.16424) [fetched]
  - The authors are mostly IBM Research. The paper uses an agent-based generator calibrated to real transactions, and the datasets are public (IBM "AMLworld"). — [arXiv HTML](https://arxiv.org/html/2306.16424v1)
  - Pattern definitions [fetched]:
    - Fan-out: node v has outgoing edges to k≥2 distinct nodes.
    - Fan-in: node v has incoming edges from k≥2 distinct nodes.
    - Gather-scatter: a fan-in and a fan-out on the same vertex.
    - Scatter-gather: a fan-out from v and a fan-in to u that go through the same set of intermediate vertices.
    - Simple cycle: starts and ends at the same vertex and visits other vertices at most once.
    - Random: like a cycle, but the funds do not return. It is a random walk among accounts the launderer controls.
    - Bipartite: a set of input accounts pays a set of output accounts.
    - Stack: a bipartite pattern with an extra bipartite layer.
    - Source: [arXiv HTML](https://arxiv.org/html/2306.16424v1)
  - The paper models the placement, layering and integration phases. Laundering labels are transitive downstream (A→B→C→D all count as laundering). — [arXiv HTML](https://arxiv.org/html/2306.16424v1)
  - The paper does NOT define time-respecting ordering inside patterns. Its only degree bound is k≥2. Laundering prevalence is about 1 in 807 to 1 in 1,948 transactions (HI/LI datasets), i.e. about 0.05–0.12%. — [arXiv HTML](https://arxiv.org/html/2306.16424v1)
- **Starnini, Tsourakakis, Zamanipour, Panisson, Allasia, Fornasiero, La Puma, Ruggeri, Scaiella, Spadaro, Spada (and others) (2021), "Smurf-Based Anti-Money Laundering in Time-Evolving Transaction Networks", ECML PKDD 2021, LNCS, DOI 10.1007/978-3-030-86514-6_11.** — [ISI PDF](https://www.isi.it/wp-content/uploads/2024/01/smurf-based-anti-money-laundering-in-time-evolving-transaction-networks_Starnini2021_Chapter_Smurf-BasedAnti-moneyLaunderin.pdf); [MLAnthology](https://mlanthology.org/ecmlpkdd/2021/starnini2021ecmlpkdd-smurfbased) [search-confirmed; full author list not verified]
  - The paper targets "smurfing" (splitting large sums into many small transfers via intermediaries). It notes that exact subgraph isomorphism search is infeasible on large graphs and proposes a pipeline to extract smurf-like motifs from a time-evolving graph. — [search summary of paper](https://mlanthology.org/ecmlpkdd/2021/starnini2021ecmlpkdd-smurfbased)
  - Later work describes the method as joining sequential transactions under a time window plus filtering thresholds. In effect it is a time-constrained scatter-gather (source → many intermediaries → same destination). — [GARG-AML arXiv 2506.04292](https://arxiv.org/html/2506.04292v1) [search snippet]
- **GARG-AML (2025, arXiv:2506.04292)** offers a "scalable and interpretable graph-based framework" against smurfing. It is relevant as a recent explainable, non-deep baseline. — [arXiv](https://arxiv.org/html/2506.04292v1) [search-confirmed only]
- **Weber et al. (2019), "Anti-Money Laundering in Bitcoin: Experimenting with Graph Convolutional Networks for Financial Forensics", KDD '19 Workshop on Anomaly Detection in Finance; arXiv:1908.02591 (Elliptic dataset).** It is ML-based, so it is relevant only as a labelled-graph benchmark idea, not as a method to adopt. — [arXiv](https://arxiv.org/abs/1908.02591) [not retrieved]
- **Temporal motifs basis:** Paranjape, Benson & Leskovec (2017), "Motifs in Temporal Networks", WSDM 2017, arXiv:1612.09259. It defines δ-temporal motifs: edges must occur in a fixed order and all within a window δ. This is the formal basis for "time-respecting" cycles and chains. — [arXiv](https://arxiv.org/abs/1612.09259) [not retrieved]
- **FATF/INTERPOL/Egmont (Nov 2023), "Illicit Financial Flows from Cyber-enabled Fraud".**
  - Laundering networks "typically" involve money mules, and criminals recruit mules at scale via social media and messaging.
  - Annex A lists risk indicators. Its exact contents were not retrieved.
  - Source: [FATF page](https://www.fatf-gafi.org/en/publications/Methodsandtrends/illicit-financial-flows-cyber-enabled-fraud.html) [search-confirmed]
- **No dedicated "FATF 2022 money mule report" was found.** The closest mule-specific regulator outputs found were:
  - the UK FCA multi-firm review "Proceeds of fraud – detecting and preventing money mules", which reports that firms flagged more than 39,000 mule-linked accounts to the National Fraud Database in 2022 — [FCA](https://www.fca.org.uk/publications/multi-firm-reviews/proceeds-fraud-detecting-preventing-money-mules) [search-confirmed]
  - AUSTRAC (2024) "Student money mules" financial crime guide — [AUSTRAC PDF](https://www.austrac.gov.au/sites/default/files/2024-06/2024_AUSTRAC_FCG_StudentMoneyMules.pdf) [search-confirmed]
- **RBI / RBIH MuleHunter.AI (Dec 2024):** RBIH built it after analysing "19 distinct patterns of mule account behaviour" with banks. It is an ML tool, but its pattern list motivates the rule features. — [Business Standard](https://www.business-standard.com/finance/news/rbi-innovation-hub-develops-mulehunter-ai-to-combat-mule-account-frauds-124120601042_1.html) [search-confirmed]
- **A commonly reported mule indicator** is an account with minimal activity over a period that suddenly receives large amounts (dormancy-then-burst). — [Tribune explainer](https://www.tribuneindia.com/news/business/explainer-what-are-mule-accounts) [secondary source]
- **FIU-IND has issued a guidance/advisory on mule accounts** listing "common characteristics/financial signature". Its text was not retrieved. An RBI circular of 7 Dec 2010 requires banks to monitor for accounts operated as money mules and report to FIU-IND. — [KPMG India 2024 "Money mules: FinCrime's Trojan horse"](https://assets.kpmg.com/content/dam/kpmg/in/pdf/2024/07/money-mules-fincrimes-trojan-horse-unveiled.pdf) [search-confirmed]
- **Indian thresholds:**
  - PML Rules require banks to report cash transactions above ₹10 lakh, and series of cash transactions "integrally connected" that aggregate to ₹10 lakh or more within a month. A tribunal treated drafts of ₹2 lakh + ₹8 lakh as one reportable series, and noted that splitting to stay below the limit does not avoid reporting. — [RBI reporting doc](https://website.rbi.org.in/documents/87730/39016390/2EFSCTR_271109.pdf); [TaxManagementIndia case](https://www.taxmanagementindia.com/visitor/Detail_Case_Laws.asp?ID=769804) [search-confirmed]
  - Rule 114B (Income-tax Rules) requires quoting PAN for cash deposits above ₹50,000 in any one day. Confirmed only via a secondary explainer; the official page text was not retrieved. — [Income Tax Dept Rule 114B](https://www.incometaxindia.gov.in/w/rule-114b); [BankBazaar](https://bankbazaar.com/pan-card/rule-114b.html)
  - The separate ₹10 lakh annual SFT cash-deposit reporting under Rule 114E is a different regime from both. — [Income Tax Dept Rule 114E](https://www.incometaxindia.gov.in/w/rule-114e)
  - A Rule-159 document dated 2026-03-25 appears on the Income Tax site, which suggests renumbering under the new Income-tax Act/Rules. Section numbers may have changed. — [Income Tax Dept](https://www.incometaxindia.gov.in/w/rule-159-1)

### Inferences
These are concrete deterministic upgrades. Each gives what it does, its source basis, false-alarm risk, how to test it, and rough effort. All thresholds go in YAML, and every hit should report the exact transaction IDs, timestamps and amounts that satisfied each condition.

1. **Time-respecting (temporal) cycle**
   - What it does: replace or augment the static `simple_cycles` check with cycles whose edges satisfy t1 < t2 < … < tk, with tk − t1 ≤ Δ (YAML, e.g. 72h) and length ≤ L (e.g. 6). Add an amount-decay tolerance: each hop amount ≥ (1−ε) × the previous one, e.g. ε = 0.2 to allow fees or skimming.
   - Implementation: run a DFS over time-sorted out-edges, starting only from edges later than the previous one.
   - Source basis: Altman cycle pattern plus Paranjape δ-temporal motifs.
   - False-alarm risk: drops significantly versus static cycles, which fire on any A↔B salary/refund pair. Remaining false alarms are family transfers and loan repayment.
   - Test: synthetic fixtures with an ordered cycle (must fire) and the same edges with shuffled times (must not fire). Also replay AMLworld HI-Small "CYCLE" labelled attempts.
   - Effort: about 1 day.
2. **Scatter-gather / smurf motif**
   - What it does: flag a source S that pays k≥3 distinct intermediaries, each of which pays the same destination D. Conditions:
     - every intermediary's outflow to D follows its inflow from S, within Δ (e.g. 48h);
     - each leg is below a structuring cap;
     - the sum reaching D is ≥ ρ × the sum leaving S (e.g. ρ = 0.8).
   - Source basis: Altman scatter-gather; Starnini smurf pipeline (time window plus filtering thresholds).
   - False-alarm risk: medium. Payroll agents and marketplace settlement look similar. Mitigate with an allowlist of known merchant or salary accounts.
   - Test: AMLworld "SCATTER-GATHER" attempts plus hand fixtures.
   - Effort: about 1 day.
3. **Gather-scatter (hub mule)**
   - What it does: flag a node with in-degree ≥ k_in from distinct senders and out-degree ≥ k_out to distinct receivers within the same window W. Require the out-flow to happen after most of the in-flow, and a flow-through ratio ≥ 0.8.
   - It combines the existing fan-in and fan-out checks on one node within a window.
   - Source basis: Altman gather-scatter.
   - False-alarm risk: medium-high for small traders. The flow-through and timing conditions are what make it specific.
   - Effort: about 0.5 day.
4. **Flow-through ratio per account and window**
   - What it does: compute out_W / in_W and the ending-balance retention per rolling window (e.g. 24h, 7d). Flag when the ratio is ≥ 0.9 and the absolute amount is above a floor.
   - This generalises the existing "rapid pass-through" from single in→out pairs to aggregated windows, so it catches split outflows.
   - Source basis: mule definition (an account used to move illicit funds, FATF 2023); the RBIH pattern family.
   - False-alarm risk: medium (salary-in, rent-out accounts). Use the time-to-exit distribution (median minutes) as a second condition.
   - Effort: about 0.5 day.
5. **Dormancy-then-burst**
   - What it does: flag an account with ≤ n transactions or ≤ ₹X over a prior dormancy window D (e.g. 90d), followed by ≥ m credits or ≥ ₹Y within a burst window B (e.g. 7d).
   - Report the dormancy gap length and the burst counts.
   - Source basis: a widely cited mule red flag (Tribune explainer; RBIH patterns; FIU-IND advisory, not retrieved).
   - False-alarm risk: medium. New accounts and annual bonuses look similar. Requiring the burst to come from many distinct counterparties helps.
   - Limitation: statement coverage must span the dormancy window, so do not fire when coverage starts inside it.
   - Effort: about 0.5 day.
6. **Velocity / counterparty-novelty**
   - What it does: count distinct new counterparties per day and transactions per hour versus the account's own baseline, using median and MAD, which is deterministic. Flag when above a multiple of baseline.
   - Source basis: RBIH behavioural patterns (general).
   - False-alarm risk: medium.
   - Effort: about 0.5 day.
7. **Structuring upgrade**
   - What it does: keep the ₹50,000 per-transaction/day band (Rule 114B PAN trigger). Add an aggregation rule: cash deposits that are individually below the band but sum to ≥ ₹10 lakh within a calendar month. This mirrors the PML "integrally connected" CTR rule, so it is an explainable regulator-anchored lead.
   - Also add a "just-below" band, e.g. ₹45,000–49,999, with a count ≥ N in a window, and a same-day split-across-branches/ATMs variant.
   - False-alarm risk: low-medium for cash-heavy small businesses.
   - Requirement: parse the instrument type (cash versus transfer) from narrations. Restrict cash rules to cash rows.
   - Effort: about 0.5 day plus narration parsing.
8. **Layering chain ("random"/bipartite/stack)**
   - What it does: flag time-respecting non-returning paths of length ≥ 3 with amount conservation, plus two-layer bipartite fan structures among matched accounts.
   - Source basis: Altman "random", "bipartite" and "stack".
   - False-alarm risk: higher. Present these as lower-priority REVIEW leads only.
   - Effort: about 1 day.
9. **Cross-cutting rules for all patterns**
   - Suppress or annotate hits that depend on any statement marked unreliable (running balance does not reconcile).
   - Report the rule name, the parameter values used and the matching transaction IDs.
   - Pin the networkx version and sort node and edge iteration so output order is deterministic.
   - Validation: an offline regression run against an AMLworld HI-Small subset. The data is public, but it is a download, so it needs a one-time manual fetch. Compute per-pattern recall/precision for each rule and use the numbers to tune YAML defaults.

### Gaps
- The FIU-IND mule-account advisory text and the exact RBIH list of 19 patterns were not retrieved. They are likely not public in full.
- No dedicated FATF 2022 money-mule report was found. The FATF 2023 cyber-enabled fraud report's Annex A indicators were not read.
- I4C/NCRP mule guidance was not found in the searches performed.
- The Starnini paper's exact parameters (Δt, amount filters) could not be extracted: the PDF was compressed and no local PDF parser was available.
- Rule 114B ₹50,000 was confirmed only via secondary sources. Post-2025 Income-tax Rules renumbering should be checked.
- AMLworld gives no recommended thresholds or time windows. The numbers above are starting defaults to tune, not values from the literature.

## Tamper-evident logs: cheap upgrades to the SHA-256 hash chain

### Takeaway
A plain hash chain detects in-place edits, but anyone who holds the database can truncate the tail or rewrite the whole chain without detection. The classic fixes are: (1) commit the head hash somewhere outside the attacker's control (anchoring/witnessing); (2) key the chain with a MAC whose key evolves forward (Schneier–Kelsey; Ma–Tsudik); (3) use a Merkle tree (Crosby–Wallach history tree; RFC 9162) to get O(log n) inclusion proofs for single entries and consistency proofs between snapshots; (4) sign tree heads with an offline key. All of these work offline with hashlib/hmac plus one signing library.

### Cited Findings
- **Schneier & Kelsey (1999), "Secure Audit Logs to Support Computer Forensics", ACM TISSEC 1(3):159–176, DOI 10.1145/317087.317089.**
  - It is a computationally cheap method that makes entries logged before a compromise impossible for the attacker to read, or to modify or destroy undetectably. It targets logs on an untrusted machine. — [Schneier.com](https://www.schneier.com/academic/archives/1999/05/secure_audit_logs_to.html) [search-confirmed]
  - The construction evolves a per-entry authentication key with a one-way hash (forward security) and hash-chains the entries. This is from prior knowledge; the full text was not retrieved. — [PDF](https://www.schneier.com/paper-auditlogs.html)
- **Kelsey & Schneier (1999), "Minimizing Bandwidth for Remote Access to Cryptographically Protected Audit Logs", RAID '99.** It reduces the information needed to verify entries. — [Schneier.com](https://www.schneier.com/academic/archives/1999/09/minimizing_bandwidth.html) [search-confirmed]
- **Crosby & Wallach (2009), "Efficient Data Structures for Tamper-Evident Logging", 18th USENIX Security Symposium, Montreal, pp. 317–334.**
  - It proposes a Merkle-tree-based "history tree" with logarithmic auditing and lookup operations. Its membership and incremental (consistency) proofs replace the O(n) verification of hash chains. — [USENIX](https://www.usenix.org/conference/usenixsecurity09/technical-sessions/presentation/efficient-data-structures-tamper-evident) [search-confirmed]
  - The slides contrast this with the hash-chain approach. — [slides](https://static.usenix.org/events/sec09/tech/slides/crosby.pdf)
- **Ma & Tsudik (2008/2009), "A New Approach to Secure Logging", DBSec 2008 (LNCS) and ACM Transactions on Storage 5(1), 2009, DOI 10.1145/1502777.1502779; IACR ePrint 2008/185.**
  - It uses forward-secure sequential aggregate (FssAgg) authentication, which folds per-entry forward-secure MACs or signatures into one aggregate. There is a private-verifiable and a public-verifiable scheme, with no online TTP or secure hardware.
  - The authors explicitly note a truncation risk if individual signatures are exposed.
  - Sources: [IACR ePrint](https://eprint.iacr.org/2008/185); [DBSec PDF](https://dl.ifip.org/index.html/db/conf/dbsec/dbsec2008/MaT08.pdf) [search-confirmed]
  - The journal venue name (ACM TOS) is from prior knowledge. The DOI prefix 10.1145/1502777 matches the search result.
- **RFC 9162 (Laurie, Messeri, Stradling; Dec 2021; Experimental), "Certificate Transparency Version 2.0".** It obsoletes RFC 6962. — [RFC 9162](https://www.rfc-editor.org/rfc/rfc9162.html) [fetched]
  - Hashing: leaf = HASH(0x00 ‖ entry), interior = HASH(0x01 ‖ left ‖ right). The prefixes give domain separation and second-preimage resistance.
  - The Signed Tree Head contains log_id, timestamp, tree_size, root_hash, extensions and signature.
  - An inclusion proof is the minimal node path from a leaf to the root.
  - A consistency proof shows that the old tree is a prefix of the new one (append-only), with at most ceil(log2 n)+1 nodes.
- **RFC 6962 (Laurie, Langley, Käsper; 2013), "Certificate Transparency".** It defines the Merkle Tree Hash and the audit/consistency path algorithms that RFC 9162 carries forward. — [RFC 6962](https://www.rfc-editor.org/rfc/rfc6962) [not retrieved]
- **RFC 3161 (Adams, Cain, Pinkas, Zuccherato; 2001), "Time-Stamp Protocol (TSP)".** A TSA signs a hash plus time, proving the data existed before that time. It needs a network TSA, so it is not usable fully offline. — [RFC 3161](https://www.rfc-editor.org/rfc/rfc3161) [not retrieved]

### Inferences
These are concrete upgrades, each with its source basis, false-alarm risk, how to test it, and rough effort.

1. **Head-hash anchoring / checkpoints (truncation and rewrite detection)**
   - What it does: at case milestones, emit a checkpoint record (seq_no, entry_count, head_hash, UTC time, operator).
   - Get it outside the machine: print it on a signed paper custody form, write it into the case diary, or email/hand it to a second officer.
   - The verifier accepts an optional `--expect-head <count>:<hash>` and fails if the chain is shorter or diverges at that index.
   - Source basis: the RFC 9162 STH concept; the Crosby–Wallach observation that hash chains need an external commitment to the head.
   - False-alarm risk: none, as this is cryptographic. The operational risk is a mistyped hash, so print it in short groups or with a checksum.
   - Test: truncate the last k rows, or rebuild the chain after editing row i; the verifier must fail against the anchored head.
   - Effort: about 0.5 day.
2. **Offline Ed25519 signed heads**
   - What it does: sign the (count, head_hash, timestamp, tool_version) tuple with an Ed25519 key kept on a removable device. Ship the public key and signatures in the export bundle, and have the standalone verifier check the signatures.
   - Source basis: RFC 9162 signed tree heads.
   - Dependency: `cryptography` or PyNaCl, because Ed25519 is not in stdlib. If strict stdlib is required, use HMAC-SHA256 with a key held by a second custodian. That is weaker: verification needs the key, and the verifier holding the key could forge.
   - False-alarm risk: none.
   - Test: flip one byte in the ledger, a signature or the head; each must fail.
   - Effort: about 0.5–1 day, plus key-handling SOP.
3. **Keyed, forward-evolving chain (Schneier–Kelsey style)**
   - What it does: store mac_i = HMAC(K_i, entry_hash_i) with K_{i+1} = SHA-256("evolve" ‖ K_i), and delete K_i after use. K_0 is written down/sealed offline at case open.
   - An attacker who later steals the machine cannot recompute MACs for past entries. They can only append from the current key.
   - Source basis: Schneier & Kelsey 1999; Ma & Tsudik FssAgg.
   - Cost: verification needs K_0, so it is a second-custodian check. It complements item 2 and does not replace it.
   - Test: an attacker rewrites the chain with valid SHA-256 links but cannot reproduce the MACs.
   - Effort: about 1 day.
4. **Merkle tree over ledger entries, with inclusion proofs in exports**
   - What it does: compute an RFC 9162-style Merkle root over the existing entry_hashes, using 0x00/0x01 prefixes, at each checkpoint.
   - For a single-exhibit export, include the entry, its inclusion path and the signed root. A third party can then verify one exhibit without the whole ledger and without seeing other cases' entries (privacy).
   - Add consistency proofs between successive checkpoints to prove append-only behaviour.
   - Source basis: Crosby & Wallach history tree; RFC 6962/9162 algorithms.
   - Implementation: about 100 lines of stdlib hashlib.
   - False-alarm risk: none. The implementation risk is off-by-one errors in the proof algorithms.
   - Test: use the RFC 9162 algorithms and test vectors (the CT reference implementations have them), plus property tests (random n, random index, verify a proof; mutate a proof and it must fail).
   - Effort: 1.5–2 days.
5. **Canonicalisation hardening**
   - What it does: pin canonical JSON (sorted keys, no whitespace, UTF-8, integers or decimal strings for amounts, never floats, and fixed timestamp formats). Include a schema/version field in every row, and hash the domain-separated tuple (version ‖ prev_hash ‖ canonical_row).
   - Source basis: the domain-separation rationale in RFC 9162. Approximating RFC 8785 JCS would be a further option, but RFC 8785 was not retrieved.
   - Test: golden-hash fixtures that must stay stable across Python versions and OSes.
   - Effort: about 0.5 day.
6. **Optional online anchoring when connectivity exists:** RFC 3161 TSA tokens over checkpoint heads. This breaks the fully-offline constraint, so it should be an optional add-on only.

### Gaps
- The full texts of Schneier–Kelsey, Crosby–Wallach and Ma–Tsudik were not retrieved this session. The construction details above (key evolution, history-tree proofs) rely on abstracts plus prior knowledge.
- No Indian legal or evidentiary guidance on hash-chained logs was researched. For example, Section 63 of the Bharatiya Sakshya Adhiniyam 2023 (electronic records certificate, formerly Evidence Act s.65B) needs a separate check.
- RFC 6962, RFC 3161 and RFC 8785 were cited without retrieval this session.
