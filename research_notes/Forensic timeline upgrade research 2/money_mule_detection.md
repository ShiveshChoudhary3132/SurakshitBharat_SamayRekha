# Money-mule and layering detection on bank-statement transaction graphs (Indian cyber-fraud focus)

Scope: concrete, explainable, deterministic rules that an offline Python tool can add, about a day each. The tool builds a money graph from the statements of a few accounts. It already has: rapid pass-through, fan-in/fan-out, structuring under ₹50k, time-respecting cycles, scatter-gather, and a poison (taint-first) upper-bound layered trace. Every rule below is a **review lead**: it must cite statement rows (account, row id, date-time, amount, counterparty, narration) and must never be presented as a conclusion.

Verification legend:
- **[V]** means I checked it against a fetched or searched source in this session.
- **[TK-unverified]** means it comes from background knowledge and was not re-checked here. The report writer should flag it or verify it before relying on it.

---

## Q1. Fund-tracing rules (FIFO, LIFO, haircut/proportional, poison, LIBR, Clayton's case) and their legal acceptance

### Takeaway
Poison and haircut are the two classic upper-bound or diffuse methods. FIFO (Clayton's case) is the deterministic, lossless rule promoted by Anderson et al. (2018). Courts in common-law systems mostly use the **lowest intermediate balance rule (LIBR)**, and between innocent victims a pro-rata (rateable) rule. They treat all such rules as equitable fictions that a court can set aside. A LIBR lower bound pairs naturally with the tool's existing poison upper bound, so each trace can report an interval [LIBR lower bound, poison upper bound].

### Cited Findings
**Crypto taint literature (the source of the rule names)**
- **Möser, Böhme & Breuker (2014).** "Towards Risk Scoring of Bitcoin Transactions", 1st Workshop on Bitcoin Research, Financial Cryptography 2014, Springer LNCS 8438, pp. 16–32. It frames taint as the risk that coins get blacklisted, and it is the usual citation for the "poison" and "haircut" methods. [V for bibliographic facts] — [researchr](https://researchr.org/publication/MoserBB14); [FC14 PDF](https://www.ifca.ai/fc14/bitcoin/papers/bitcoin14_submission_15.pdf)
  - Poison: every output of a transaction with any tainted input is treated as 100% tainted.
  - Haircut: taint is spread in proportion to value. In the wallet example (3 stolen coins, 7 clean), every spend is 30% tainted.
  - These definitions come from secondary descriptions; I did not read the original paper's section. [V secondary] — [arXiv 1901.01769 (Anderson et al., Making Bitcoin Legal)](https://arxiv.org/pdf/1901.01769.pdf)
- **Anderson, Shumailov, Ahmed & Rietmann (2018).** "Bitcoin Redux", WEIS 2018 (Workshop on the Economics of Information Security), Cambridge. Main claims:
  - Two legal principles, the nemo dat rule and Clayton's case, make crime tracing possible.
  - Clayton's case sets FIFO: withdrawals are deemed drawn against the earliest deposits.
  - FIFO is lossless, so it can also trace backwards from any coin to reconstruct its ancestry.
  - Linode theft (46,653 BTC stolen in 2012): haircut taints 16,855,619 addresses (93%), while FIFO taints 254,120 (1.3%). This is the WEIS slides figure. Another version of the paper reportedly gives a FIFO figure of 371,544, so the numbers differ between versions.
  - Critics call FIFO and proportional matching arbitrary.
  - [V via search snippets; I could not text-extract the PDF] — [Bitcoin Redux PDF](https://www.cl.cam.ac.uk/~rja14/Papers/bitcoin-redux.pdf); [WEIS 2018 slides](https://www.cl.cam.ac.uk/~rja14/Papers/bitcoin-redux-weis2018.pdf); [Schneier summary](https://www.schneier.com/blog/archives/2018/03/tracing_stolen_.html)
- **Tironsakkul, Maarek, Eross & Just (2019).** "Probing the Mystery of Cryptocurrency Theft: An Investigation into Methods for Taint Analysis", arXiv:1906.05754 (v3 Dec 2019, marked "under review"; no venue given). [V] — [arXiv HTML](https://arxiv.org/html/1906.05754v3)
  - It defines Poison (all outputs tainted), Haircut (proportional), FIFO, and two new methods:
    - **LIFO**: the last input is distributed first.
    - **TIHO (Taint In, Highest Out)**: tainted inputs go first to the highest-value outputs, on the assumption that small outputs are change.
  - It also uses **address profiling**: tainting stops at "service addresses", meaning the top 99th percentile by transaction count.
  - Bter theft (T1), 15-day window, tainted transactions per method: HaircutAP 502,196; FIFOAP 7,559; LIFOAP 7,125; TIHOAP 5,089.
  - Betcoin theft (T2): HaircutAP 26,799; FIFO 783; LIFO 723; TIHO 597.
  - Hypothesis H4 ("theft funds reach service addresses more") was supported. H1 (reused addresses) and H5 (transaction frequency) were not.

**Court tracing rules for commingled bank accounts**
- LIBR in US courts [V] — [5th Cir. unpublished opinion 00-50358](https://www.ca5.uscourts.gov/Opinions/unpub/00/00-50358.0.wpd.pdf); [10th Cir. via FindLaw](https://caselaw.findlaw.com/court/us-10th-circuit/1004530.html); [Cozen, "A Taxonomy of Tracing Rules"](https://cozen.com/news-resources/publications/2018/a-taxonomy-of-tracing-rules-one-size-does-not-fit-all); [Bankr. D. Neb.](https://www.neb.uscourts.gov/node/1318)
  - The claim is capped at the lowest balance the account reaches after the trust funds go in.
  - If the account hits zero, nothing is traceable in that account.
  - Later deposits from others do not replenish the claim.
  - In one 5th Circuit case, recovery fell from about $8,691 to $20.63 because the balance dipped to $20.63.
  - The rule's basis is the Restatement (Second) of Trusts §202.
  - Courts list the alternatives as LIBR, pro rata, FIFO and LIFO.
- LIBR is an "equitable fiction" [V] — [10th Cir. via FindLaw](https://caselaw.findlaw.com/court/us-10th-circuit/1004530.html)
  - Courts may decline it where equity does not warrant it.
  - In particular, courts refuse it where the commingled account consists largely of funds from other fraud victims.
  - In bankruptcy, the court must weigh the other creditors' claims first.
- **Clayton's case** (Devaynes v Noble, 1816) is the English FIFO rule for running accounts. Anderson et al. present it as the key precedent. [V that Anderson relies on it] — [Bitcoin Redux](https://www.cl.cam.ac.uk/~rja14/Papers/bitcoin-redux.pdf)
- Limits on Clayton's case, all [TK-unverified]:
  - English courts declined Clayton's case among multiple innocent victims where it would be impractical or unjust, and used pari passu (rateable) sharing instead: *Barlow Clowes International v Vaughan* [1992] 4 All ER 22 (CA); *Russell-Cooke Trust Co v Prentis* [2002] EWHC 2227 (Ch).
  - *Re Hallett's Estate* (1880): a wrongdoer is presumed to spend their own money first. LIBR follows from this presumption.
  - *Re Oatway* [1903]: the claimant may elect the asset bought with the account if the rest was dissipated. This is non-deterministic, so it does not suit an automated tool.
  - US Ponzi cases (*Cunningham v Brown*, 1924) favour rateable distribution among victims.
- Australian and Oxford academic discussions of tracing exist but I did not read them. — [Melbourne ULR 2019](https://austlii.edu.au/au/journals/MelbULawRw/2019/12.pdf); [ORA Oxford](https://ora.ox.ac.uk/objects/uuid:cd1532b8-a04f-44cf-8a40-89f50ecf1319/files/rm613mz40v)

**Indian practice (operational, not doctrinal)**
- CFCFRMS behaves like an automated "money hunt": it crawls from account to account and marks as much of the disputed amount as it can trace. Freezes often cascade from Layer 1 into Layer 2 and Layer 3 accounts. This is commentary, not an official description. [V secondary] — [LiveLaw, "Problem With CFCFRMS"](https://www.livelaw.in/articles/cfcfrms-reading-mha-new-account-freeze-sop-537503)
- In effect this is closer to poison or FIFO-style marking than to LIBR. That is why the tool should show both bounds.

### Inferences — concrete algorithms
**A. LIBR lower bound when statement balances are known** (one account, single claimant, deterministic)
```
Input : rows sorted by (value_datetime, statement_row_no); each row has credit/debit amt and
        closing balance B_i as printed; set S of tainted credit rows (from victim/upstream trace).
State : taint τ = 0
for row i in order:
    if row i is credit and i ∈ S:   τ = τ + amt_i              # taint enters
    # do NOT add clean credits to τ (no replenishment rule)
    τ = min(τ, max(B_i, 0))                                     # balance caps residual taint
    record (i, τ, binding = (τ == B_i))                          # explain which row hit the floor
Output: residual traceable taint τ_end; the row(s) where τ was cut (the "lowest intermediate balance" rows).
```
- This is the same as the "clean-money-out-first" ledger (the Re Hallett presumption). Keep two buckets c (clean) and τ (taint), starting with c = opening balance from the statement. On a debit d:
  - x = min(c, d); c −= x; y = d − x; τ −= y
  - Emit **y as the lower-bound tainted amount sent to that debit's payee**.
  - This gives a forward-trace lower bound for each outgoing edge, which is LIBR's companion for layered tracing. Recurse into the payee account if its statement is available.
- **Balance reconciliation is mandatory.** Check B_i = B_{i−1} + cr − dr for every row. A mismatch means missing rows, a statement gap, or a parse error. Flag it, and mark the LIBR result as unreliable from that row onward.
- **Intra-day ordering.** Indian statements often give a date with no time. Order by statement row number, and if that is ambiguous, take the worst case for the lower bound: debits before credits on the same date. Report which assumption was used.
- **Multiple victims in one mule account.** Courts lean to pro-rata in this case. Compute per-victim shares of τ in proportion to each victim's tainted inflow still present at each cut (haircut applied only to the taint bucket). Label it "rateable allocation (Barlow Clowes-style) [TK-unverified legal basis]".

**B. Other rules to expose as user-selectable modes**, each deterministic:
- **FIFO (Clayton)**: a queue of credit lots; each debit consumes the oldest lots first. It gives per-edge provenance and is lossless and backward-traceable.
- **LIFO**: a stack instead of a queue.
- **Haircut (proportional)**: each debit carries taint fraction τ/(c+τ).
- **Poison**: the existing upper bound.
- **TIHO**: taint goes first to the largest debits within the same day or batch. It suits splitting into "main transfer plus small fee".
- Report all of them side by side for the same edge, e.g. "₹3,20,000 to A/c XXXX1234 (row 57): LIBR ≥ ₹1,10,000; FIFO ₹2,00,000; haircut ₹1,84,000; poison ≤ ₹3,20,000".
- **Service-node stop rule** (Tironsakkul's address profiling): stop propagating taint at nodes that look like services, such as merchant aggregators, payment gateway nodal or escrow accounts, or very-high-degree counterparties. Report "trace stopped at service node". This mirrors the 2026 MHA SOP, under which prospective holds target first-layer mule accounts, not nodal, pool or escrow accounts. [V] — [search summary of MHA SOP 02.01.2026](https://mpsja.mphc.gov.in/Joti/pdf/LU/SOP%20FOR%20NCRP-CFCFRMS,%20CUSTODY,%20RESTORATION%20MONEY%20&%20GRIEVANCE%20REDRESSAL.pdf)

### Gaps
- I found no Indian appellate judgment applying LIBR or Clayton's case to cyber-fraud mule accounts. Indian freezes run under CrPC s.102 / BNSS s.106 and the MHA SOP, not under equitable tracing doctrine. Commentary on BNSS s.106 freezes exists. — [IJLMH](https://ijlmh.com/article/view/arbitrary-freezing-of-bank-accounts-in-cyber-crime-investigations-a-critical-analysis-of-section-106-bnss-and-the-plight-of-the-innocent/192)
- I could not text-extract the Bitcoin Redux PDF, so its exact discussion of Barlow Clowes or LIBR (if any) is unverified.
- I did not read the original Möser 2014 text for its exact poison/haircut wording.

---

## Q2. Temporal motifs and the laundering patterns still missing from the tool

### Takeaway
AMLworld (Altman et al., NeurIPS 2023 Datasets & Benchmarks) defines eight patterns. The tool already covers fan-in, fan-out, scatter-gather and cycle. Still missing are **gather-scatter, random (non-returning walk), bipartite and stack**. **Chain/peel** is not an AMLworld pattern but is the most common Indian layer-to-layer shape. All of them can be implemented as δ-windowed, time-respecting motif checks (Paranjape et al. 2017), with Kovanen-style Δt adjacency as the stricter variant.

### Cited Findings
- **Paranjape, Benson & Leskovec (2017).** "Motifs in Temporal Networks", WSDM 2017, arXiv:1612.09259. [V] — [arXiv](https://arxiv.org/pdf/1612.09259); [SNAP page](https://snap.stanford.edu/temporal-motifs/)
  - A δ-temporal motif is an ordered sequence of timestamped edges that matches a directed multigraph pattern, with every edge inside a window of δ time units.
  - Differencing counts across δ values (e.g. δ=60 min minus δ=30 min) isolates motifs that take 30–60 min to form.
  - Their counting algorithms run up to 56.5× faster than a baseline.
- **Kovanen et al. (2011).** "Temporal motifs in time-dependent networks", J. Stat. Mech. P11005 [venue TK-unverified]. Their definition constrains the gaps between *consecutive* edges, unlike Paranjape's whole-motif window. [V that the definitions differ] — [arXiv 2112.14871 comparison](https://arxiv.org/pdf/2112.14871.pdf)
  - Kovanen's "consecutive events" restriction means no other event touches the node between two adjacent motif events. [TK-unverified detail]
- **Altman, Blanuša, von Niederhäusern, Egressy, Anghel & Atasu (2023).** "Realistic Synthetic Financial Transactions for Anti-Money Laundering Models", NeurIPS 2023 Datasets & Benchmarks, arXiv:2306.16424. [V] — [arXiv HTML v3](https://arxiv.org/html/2306.16424v3); [NeurIPS proceedings](https://proceedings.neurips.cc/paper_files/paper/2023/hash/5f38404edff6f3f642d6fa5892479c42-Abstract.html)
  - Section 3.2 pattern definitions, paraphrased:
    - **Fan-out**: a vertex with out-edges to k≥2 distinct vertices.
    - **Fan-in**: in-edges from k≥2 distinct vertices.
    - **Gather-scatter**: fan-in and fan-out on the *same* vertex.
    - **Scatter-gather**: fan-out from one vertex and fan-in to another, through the *same* intermediate set (the figure shows 4 intermediates).
    - **Simple cycle**: starts and ends at the same vertex; other vertices are visited at most once.
    - **Random**: like a cycle, but funds do not return. It is a random walk among accounts the launderer controls (e.g. shell companies).
    - **Bipartite**: funds move from a set of input accounts to a set of output accounts.
    - **Stack**: a bipartite pattern with one additional bipartite layer.
  - Laundering labels are transitive. Example: $100 illicit goes to B, B sends $50 to C, and C sends $25 to D; all three edges are laundering. Labels also propagate through commingled funds. The paper gives no explicit decay or fee rule.
  - Placement comes from 9 source crimes. Integration is modelled as normal-looking payments; LI-Large has 81,143 "other" laundering transactions.
  - Datasets: HI-Small (5M transactions, 1 in 981 laundering, 10 days) through LI-Large (176M, 1 in 1,750, 97 days). They are on Kaggle as "IBM Transactions for Anti Money Laundering (AML)".
- **Cash-out depth** (UK FCA multi-firm review, 23 Sep 2026; 140 cases, 22 firms). [V] — [FCA](https://www.fca.org.uk/publications/multi-firm-reviews/money-mules-activity-cashing-out-findings)
  - Cash-out is concentrated between the **2nd and 5th mule account**, peaking at the 2nd.
  - By cash-out, funds have usually been split into smaller payments.
  - The finding supports a chain-depth rule.

### Inferences — exact definitions to implement
Notation: an edge e = (u→v, t, amt, row). δ is the motif window. τ_max is the maximum per-hop dwell. "Time-respecting" means each hop's timestamp is ≥ the previous hop's.

1. **Gather-scatter at hub h.**
   - Condition: there are inflows I = {(s_i→h, t_i, a_i)} with |distinct s_i| ≥ k_in, and outflows O = {(h→d_j, t'_j, b_j)} with |distinct d_j| ≥ k_out.
   - Ordering: max(t_i) ≤ min(t'_j) (strict variant), or each b_j has some t_i ≤ t'_j (relaxed variant).
   - Window: max(t'_j) − min(t_i) ≤ δ.
   - Conservation: 0.8 ≤ Σb/Σa ≤ 1.02 (tolerance for charges).
   - Explanation: list the inflow rows, the outflow rows, the ratio, and the span.
   - The tool's existing fan-in and fan-out are one-sided; this rule joins them on the same hub under time ordering. That is the Indian "collection mule then distribution mule" signature.
2. **Bipartite.**
   - Condition: sources A (|A| ≥ 2) and sinks Z (|Z| ≥ 2), A ∩ Z = ∅, with edges A→Z inside δ.
   - Density: edge density |E(A,Z)|/(|A||Z|) ≥ ρ, e.g. 0.5.
   - Separation: A has no inflows from Z within δ, and conservation holds on the A side.
   - Detection with only a few statements: find a set of observed accounts (from different statements) that pay into a shared counterparty set within δ. Compute this as the bicliques of the counterparty co-occurrence matrix, using greedy maximal bicliques. Bound the size to keep it deterministic and cheap.
3. **Stack.**
   - Condition: two bipartite layers A→M and M→Z with M disjoint from A and Z.
   - Time: each M-node's outflows follow its inflows within τ_max.
   - Conservation per M-node.
   - This is the generalisation of scatter-gather to more than one source or sink.
4. **Random (non-returning walk).**
   - Condition: a time-respecting path v0→v1→…→vk, k ≥ 3, with distinct nodes and no return to v0.
   - Each hop: dwell t_{i+1} − t_i ≤ τ_max, and amount ratio amt_{i+1}/amt_i ∈ [0.5, 1.02].
   - The walk stays among "controlled" accounts, i.e. nodes with low external degree inside the graph.
5. **Chain / peel chain.** Not in AMLworld. The peel-chain concept comes from bitcoin work (Meiklejohn et al. 2013, IMC, "A Fistful of Bitcoins") [TK-unverified].
   - Condition: a path where at each hop the node forwards most of the value onward and "peels" a small share to a side sink (cash withdrawal, ATM, POS, crypto exchange, or a third party).
   - Per hop: forward_i ≥ 0.7·in_i and peel_i ≤ 0.3·in_i, with peel_i usually ≤ ₹50k or round.
   - Depth ≥ 3. Total peeled = Σpeel.
   - Report the hop depth, because the FCA finds cash-out peaks at the 2nd–5th mule.
   - Indian "Layer N" labels map directly onto chain depth from the victim's debit.
6. **Implementation pattern.**
   - Count δ-temporal motifs using Paranjape's sliding-window approach on a small graph (a few accounts gives at most ~10^4–10^5 edges, so exact enumeration with pruning by δ is fine).
   - Run each motif at several δ (1 h, 6 h, 24 h, 72 h) and report the smallest δ at which it appears. Faster motifs are more suspicious.
   - AMLworld's scatter-gather window is 6 h. Altman et al. describe the GFP feature window as six hours [V], so 6 h is a defensible default.

### Gaps
- AMLworld does not publish numeric generator ranges for degree, amount decay or time spans in the main text. Only node-count bins (2–4 … 18+) and pattern counts (e.g. 277 fan-outs covering 2,014 transactions) are given.
- I did not re-read Kovanen 2011 to confirm its exact consecutive-event constraint.

---

## Q3. Flow conservation, dwell time, velocity and mule-behaviour signals

### Takeaway
The most robust single-account signals are explainable ratios:
- in/out conservation over a rolling window;
- dwell time, i.e. the FIFO lot holding duration;
- near-zero residual balance after the out-transfers;
- an activity burst after dormancy or right after account opening.

These match regulators' red flags (e.g. FCA "minimal activity then large sums") and RBIH's description of MuleHunter.AI as tracking illicit fund flows.

### Cited Findings
- **Dormant then sudden large sums.** Accounts with minimal activity over a period that suddenly receive large sums are among the most common mule red flags (FCA, as reported by Tribune India). [V secondary] — [Tribune India explainer](https://www.tribuneindia.com/news/business/explainer-what-are-mule-accounts)
- **Account age.** In 2025, 47.1% of UK accounts offboarded for suspected mule activity were within a year of opening: 55,353 within 3 months, 28,739 at 3–6 months, 30,892 at 6–12 months. EMIs offboarded 74.1% within 6 months. Retail banks offboarded 45.4% only after more than 2 years, which shows that older accounts also get turned into mules. [V] — [FCA 2026](https://www.fca.org.uk/publications/multi-firm-reviews/money-mules-activity-cashing-out-findings)
- **Cash-out channels.** Card payments (many low-value, or higher-value to local merchants) look like ordinary spending. Also used: cash withdrawals, international transfers (South Asia, West Africa, Middle East), and crypto (lower volume, higher value). Some accounts were reused for several fraud types. [V] — [FCA 2026](https://www.fca.org.uk/publications/multi-firm-reviews/money-mules-activity-cashing-out-findings)
- **Mule instructions.** Mules are told to withdraw cash, buy crypto or gift cards, or wire money abroad. [V] — [FDIC OIG](https://www.fdicoig.gov/public-service-alert-money-mules)
- **MuleHunter.AI.** Built by the Reserve Bank Innovation Hub after analysing **19 distinct mule behaviour patterns** with banks. Announced in December 2024, piloted with two large public sector banks, and offered free to banks. At least 15 more banks were to adopt it by about October 2025. The 19 patterns are not public. [V, news] — [Business Standard Dec 2024](https://www.business-standard.com/finance/news/rbi-innovation-hub-develops-mulehunter-ai-to-combat-mule-account-frauds-124120601042_1.html); [Business Standard Aug 2025](https://www.business-standard.com/industry/banking/15-more-banks-to-adopt-rbi-s-mulehunter-fraud-detection-tool-by-october-125080101845_1.html); [Business Today](https://www.businesstoday.in/amp/personal-finance/banking/story/what-is-mulehunterai-rbis-latest-initiative-to-tackle-financial-frauds-456480-2024-12-06)
- **I4C and RBIH MoU (May 2026).** Signed to feed I4C Suspect Registry data into AI mule detection. [V secondary] — [Kamaraj IAS summary](https://www.kamarajiasacademy.com/current-affairs/pdf/i-4-c-and-rbi-innovation-hub-sign-mo-u-to-curb-mule-accounts)
- **KPMG India (2024).** Links Indian mule growth to phishing, malware, account takeover and APP fraud. [V] — [KPMG India 2024](https://assets.kpmg.com/content/dam/kpmg/in/pdf/2024/07/money-mules-fincrimes-trojan-horse-unveiled.pdf)

### Inferences — rules (each about a day)
1. **Window conservation ratio.**
   - Formula: CR(a, W) = Σout(a, [t, t+W]) / Σin(a, [t, t+W]), over rolling W ∈ {24 h, 72 h, 7 d}.
   - Flag when CR ∈ [0.9, 1.02] *and* Σin ≥ X (e.g. ₹1 lakh) *and* the window holds ≥ 3 transactions.
   - Cite the rows that make up both sums.
   - This generalises the existing rapid pass-through rule from single pairs to aggregates.
2. **FIFO dwell time.**
   - Using the FIFO lot ledger from Q1, every debit consumes lots. Dwell = t_debit − t_credit_lot.
   - Report the median and the share of inflow value with dwell < 1 h, < 24 h.
   - Lead when ≥ 80% of the window's inflow value leaves within 24 h.
   - This is deterministic, it reuses the Q1 code, and it cites both the credit row and the debit row.
3. **Residual-balance floor.**
   - After each burst (cluster of inflows and outflows), check the closing balance: B_after ≤ max(₹1,000, 2% of burst inflow).
   - Combined with the conservation ratio, this is the "near-zero balance after transfers" signal.
   - Use the printed balance column (see the reconciliation step in Q1).
4. **Dormant-then-active.**
   - Dormancy: a gap G ≥ 90 days with no customer-initiated transactions (ignore interest credits, SMS or charges debits, and minimum-balance penalties identified from the narration).
   - Then, within 7 days, the first burst has Σin ≥ 10× the account's pre-gap monthly median inflow, or ≥ ₹1 lakh.
   - Variant for new accounts: the first credit falls within 30 days of the account-open date (if the statement header shows it) and is large.
5. **Velocity and turnover.**
   - Turnover = (Σin + Σout)/(average daily balance) over 30 days. Mule accounts have very high turnover with a low average balance.
   - Also compute counterparty novelty: the share of inflow value from counterparties first seen in the last 7 days.
6. **Channel switch on exit.**
   - Inflows arrive via UPI/IMPS/NEFT from many payers; outflows go via ATM/cash cheque/self-transfer/POS or a single IMPS beneficiary.
   - Parse channels from narration tokens (UPI/, IMPS/, NEFT/, ATW/ATM, CHQ, POS, NACH).
   - Matches the FCA cash-out channels and the FDIC instructions.
7. **Amount shape.**
   - Round amounts (multiples of ₹1,000 or ₹10,000).
   - Repeated identical amounts, or amounts just under per-transaction channel limits.
   - Credits that are exact splits of a known victim debit (subset-sum match within a tolerance, bounded search).
8. **Scoring.** Use an additive, documented points table and no ML. Every point must name its rule id and its rows.

### Gaps
- The 19 MuleHunter.AI patterns are not published. I found no RBIH technical paper.
- I found no peer-reviewed study that quantifies Indian mule dwell times. The thresholds above are engineering defaults, not empirically sourced.

---

## Q4. Indian regulatory and operational context

### Takeaway
Indian police and banks think in **"layers"**: Layer 1 is the first recipient of victim funds (usually the mule), and Layers 2, 3 and onward are the subsequent hops. CFCFRMS (via the 1930 helpline and NCRP) propagates holds down the layers. The tool should therefore output an NCRP-style layer table that maps chain depth to accounts, held or traceable amounts, and rows. RBI's 2024 Fraud Master Directions (succeeded by the 2026 Directions) frame detection as EWS / Red-Flagged Accounts.

### Cited Findings
- **Layer definitions.** Layer 1 is the first recipient, often a mule. Layers 2 and 3 are subsequent recipients. Freezes "routinely cascade" down to Layer 2 and Layer 3. [V secondary] — [LiveLaw](https://www.livelaw.in/articles/cfcfrms-reading-mha-new-account-freeze-sop-537503); [MHA SOP for NCRP-CFCFRMS (hosted by MP judicial academy)](https://mpsja.mphc.gov.in/Joti/pdf/LU/SOP%20FOR%20NCRP-CFCFRMS,%20CUSTODY,%20RESTORATION%20MONEY%20&%20GRIEVANCE%20REDRESSAL.pdf)
- **MHA SOP of 2 January 2026** [V via search snippets; SOP PDF not opened]:
  - Adds a Money Restoration Module and a Grievance Redressal Module.
  - Provides a "prospective hold" on future credits, mainly for first-layer mule accounts and not for nodal, pool or escrow accounts.
  - Freezing is an investigative measure, not a finding of guilt.
- **Scale.** As of 30 June 2026, 32.08 lakh Layer-1 mule accounts and 30.48 lakh suspect identifiers had been shared with participating entities through I4C's Suspect Registry (MHA/PIB figure as reported). [V secondary] — [search summary citing PIB](https://www.drishtiias.com/pdf/1793425777.pdf)
- **CBI cases.** Mule accounts were used to launder digital-arrest proceeds, and a bank manager was arrested for helping open mule accounts. [V news] — [Moneylife, CBI Mumbai–Myanmar trail](https://moneylife.in/article/from-mumbai-to-myanmar-cbi-uncovers-trail-of-cyber-frauds-mule-accounts-and-human-trafficking/78831.html); [Deccan Herald](https://www.deccanherald.com/amp/story/india%2Fmaharashtra%2Fcbi-arrests-bank-manager-in-mumbai-for-helping-to-open-mule-accounts-in-digital-arrest-fraud-3796375)
- **Illegal payment gateways** built on mule accounts. [V news] — [Moneylife](https://moneylife.in/article/fraud-alert-illegal-payment-gateways-and-mule-bank-accounts/75513.html)
- **"Free money" apps** recruiting young users as mules. [V news] — [Moneylife](https://moneylife.in/article/fraud-alert-how-free-money-apps-can-turn-young-bank-users-into-cybercrime-mules/81032.html)
- **RBI Master Directions on Fraud Risk Management** (Commercial Banks and AIFIs), 15 July 2024, RBI/DOS/2024-25/118:
  - A Board-approved EWS and RFA framework, with EWS indicators approved by the Risk Management Committee of the Board.
  - A Data Analytics and Market Intelligence Unit.
  - Superseded by the RBI (Commercial Banks – Fraud Risk Management) Directions, 2026 (RBI/DoS/2026-27/412). That text defines a Red Flagged Account as one where one or more EWS indicators raise suspicion and trigger deeper investigation.
  - The retrieved text lists no specific mule indicators.
  - [V] — [RBI MD 2024](https://www.rbi.org.in/Scripts/BS_ViewMasterDirections.aspx?id=12702); [RBI 2026 Directions](https://rbi.org.in/scripts/BS_ViewMasDirections.aspx?id=13641)
- **RBI circular (Dec 2010).** Tells banks to monitor for "money mules" used in phishing and identity-theft schemes and to report STRs to FIU-IND. [V secondary; wording truncated] — [search summary](https://www.fca.org.uk/cy/node/120671) (search surfaced it; primary RBI URL not retrieved)
- **PMLA and tax thresholds**, all [TK-unverified, re-check against PMLA (Maintenance of Records) Rules 2005 and Income-tax Rules]:
  - **CTR**: all cash transactions above ₹10 lakh (or foreign-currency equivalent), and all series of integrally connected cash transactions below ₹10 lakh each that aggregate above ₹10 lakh within a month. Filed monthly with FIU-IND.
  - **STR**: filed within 7 days of the reporting entity concluding the transaction is suspicious. There is no threshold.
  - **CCR**: counterfeit currency. **NTR**: receipts above ₹10 lakh for non-profit organisations. **CBWTR**: cross-border wire transfers above ₹5 lakh.
  - **Rule 114B, Income-tax Rules**: PAN is required for cash deposits above ₹50,000 in a day.
  - **s.269ST, Income-tax Act**: receiving ₹2 lakh or more in cash in a day or a single transaction is prohibited.
  - The tool's "structuring under ₹50,000" rule therefore targets the PAN-quoting threshold for **cash**. Applied to UPI/IMPS it is a heuristic only.
- **FIU-IND.** I could not retrieve FIU-IND's own red-flag-indicator list (published to reporting entities; possibly not public). [Gap]

### Inferences — Indian typologies mapped to rules
Synthesised from the news and SOP sources above. Treat the specific patterns as [TK-unverified typology].
- **Digital-arrest and investment scams.**
  - The victim makes one or a few large RTGS/NEFT/IMPS payments, often to a current account of a shell firm or proprietorship (Layer 1).
  - Layer 1 makes a rapid fan-out (gather-scatter if there are many victims) to 5–30 Layer-2 savings accounts, split into sub-lakh amounts.
  - Layer 2/3 then cash out by ATM or cheque withdrawal by the mule, buy crypto (USDT via P2P), or transfer to "payment gateway" or merchant accounts.
  - Rules that fire: gather-scatter, chain/peel with depth tracking, conservation ratio, channel switch.
- **Investment, task and part-time job scams.** Many small victim UPI credits fan in to a Layer-1 account, followed by stack or bipartite layering among Layer-2 accounts that share counterparties. Bipartite detection across the few statements available is the key gap.
- **Output for police workflow.** A "Layer report" per victim debit row: Layer n | account | inflow rows | traced amount [LIBR lower, FIFO, poison upper] | onward rows | cash-out rows | still-held balance at statement end (LIBR τ_end). This mirrors CFCFRMS's layer view, but adds bounds so that over-freezing on poison-style marking is visible. That addresses the LiveLaw critique.

### Gaps
- No official I4C document defining "layer" precisely was retrieved; the definitions come from LiveLaw and secondary commentary.
- I found no official CFCFRMS statistics on the amount saved in this session.
- FIU-IND's red-flag indicators (e.g. its 2024–25 cyber-fraud typologies) were not found publicly.
- I did not retrieve an official police typology document for digital-arrest layering.

---

## Q5. Pitfalls and false-positive sources

### Takeaway
Most false positives come from legitimate pass-through structures: salary and payroll, merchant settlements, payment-aggregator nodal accounts, family pooling, loan disbursement and EMI, broker or trading sweeps, and rent collection. Rules need an allow-list or "service node" stop, narration-based context, and bounded claims. Parsing and ordering artefacts in statements are a second major source.

### Cited Findings
- **Card cash-out looks like normal spending.** Card-based cash-out at local merchants can look like ordinary consumer spending. [V] — [FCA 2026](https://www.fca.org.uk/publications/multi-firm-reviews/money-mules-activity-cashing-out-findings)
- **Different evidence thresholds.** The evidential bar for filing to a fraud database (reasonable grounds, rigorous evidence) differs from the bar for account closure. Only 15.3% of offboarded customers were filed in 2025. Suspicion is not proof. [V] — [FCA 2026](https://www.fca.org.uk/publications/multi-firm-reviews/money-mules-activity-cashing-out-findings)
- **Freezing is not guilt.** Freezing is an investigative measure, and cascading freezes harm innocent Layer-2/3 holders. Nodal, pool and escrow accounts are excluded from prospective holds. [V secondary] — [LiveLaw](https://www.livelaw.in/articles/cfcfrms-reading-mha-new-account-freeze-sop-537503); [IJLMH on BNSS s.106](https://ijlmh.com/article/view/arbitrary-freezing-of-bank-accounts-in-cyber-crime-investigations-a-critical-analysis-of-section-106-bnss-and-the-plight-of-the-innocent/192)
- **Haircut and poison over-taint.** They over-taint massively (Linode: 93% of addresses under haircut vs 1.3% under FIFO). Stopping at service addresses reduces spurious spread. [V] — [Bitcoin Redux slides](https://www.cl.cam.ac.uk/~rja14/Papers/bitcoin-redux-weis2018.pdf); [Tironsakkul et al. 2019](https://arxiv.org/html/1906.05754v3)
- **LIBR has limits too.** Courts reject LIBR where the account is mostly other victims' money, so LIBR is not universally "the right answer". [V] — [10th Cir.](https://caselaw.findlaw.com/court/us-10th-circuit/1004530.html)

### Inferences — mitigations to build in
- **Salary and payroll.** Monthly periodicity, the same employer counterparty, and NEFT "SAL"/"SALARY" narration. Outflows right after salary (rent, SIP, EMI, credit-card bill) produce CR ≈ 1 and short dwell. Suppress or down-weight when the inflow comes from a recurring counterparty with a period of 28–31 days.
- **Merchant settlements and aggregators.** Credits from Razorpay, Paytm, PhonePe, BharatPe-style settlement narrations, or a high-degree counterparty, followed by supplier payouts, look like gather-scatter. Treat them as service nodes: stop the trace and lower the score. Conversely, a personal savings account receiving many P2P UPI credits labelled as business, with immediate exit, matches the illegal "payment gateway" mule typology (Moneylife). Do not suppress that case.
- **Family and joint pooling, self-transfers.** Transfers between accounts of the same holder (name match, "SELF" narration) inflate fan-in, fan-out and cycles. Collapse them into one entity node, or label them explicitly.
- **Loan, EMI, broker, mutual fund and FD sweeps.** Auto-sweeps and FD break or credit, NACH debits, and broker pay-in or pay-out create round amounts, cycles and fast in/out. Detect them from narration tokens (NACH, ACH, SWEEP, FD, BSE/NSE clearing), and exclude them from cycle and conservation rules.
- **Rent and society collections, chit funds, wedding or medical crowdfunding.** These are legitimate fan-ins. Require the exit side (channel switch, near-zero residual) before flagging.
- **Statement artefacts.**
  - Date-only timestamps can create false time-respecting orderings. Report the ordering assumption, and require strict inequality only across different dates unless times exist.
  - Reversals and chargebacks ("REV", "RETURN") look like cycles. Pair and net them first.
  - Duplicate rows across overlapping statements need deduplication by (date, amount, reference no.).
  - OCR errors in the balance column break LIBR. Use the reconciliation check (Q1).
- **Partial graph bias.** With only a few accounts' statements, unobserved counterparties hide true cycles or bipartite structure, and degree measures are truncated. Label outputs "observed-graph only".
- **Threshold gaming and Indian limits.** Splitting under ₹50k applies to cash, per Rule 114B [TK-unverified]. For UPI, amounts near the app or bank per-transaction limits are common in legitimate use too. Keep structuring as low-weight evidence.
- **Language discipline.** Each finding should read "Lead: pattern X observed in rows …; alternative explanations: …; requires KYC/bank confirmation". Never use "mule" as a label for a person.

### Gaps
- I found no published false-positive rates for rule-based mule detection in Indian banks.
- No authoritative list of Indian payment-aggregator settlement narration formats was found. These must be built empirically from the user's statements.
