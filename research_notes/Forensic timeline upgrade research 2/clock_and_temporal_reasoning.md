# Robust clock-offset estimation, timestamp-uncertainty propagation and causality checking for forensic timelines

Scope: algorithms an offline, deterministic, CPU-only Python+numpy tool could add in about a day each. The tool already has UTC interval timestamps with provenance, WLS device offsets from anchor pairs with one-sided delay ranges, BIC drift/step/zone checks and a leave-one-out (LOO) wrong-anchor check.

Verification legend: **[V]** means I read the primary text, or extracted it from the PDF. **[V-cite]** means existence and bibliographic details were confirmed only through citing works or listings; I did not read the full text. **[UNV]** means from background knowledge only, with no source fetched this session. Treat [UNV] items as needing a check before you cite them.

## 1. Robust alternatives and cross-checks for the offset/drift fit (Theil–Sen, M-estimators, RANSAC, pairwise-slope medians, Moon LP, Paxson)

### Takeaway
For one-sided (always-positive) delays, the fit that matches the physics is a **lower-envelope fit**. This is Moon, Skelly & Towsley's LP: find the line under every point that is closest to the points in total. It reduces to a 2-variable LP or a lower-convex-hull walk, and it costs O(n) to O(n log n). Paxson's method is the robust-statistics counterpart. It takes the minimum of each segment, then the median of all pairwise slopes (Theil–Sen) of those minima. Both make cheap, deterministic cross-checks against the existing WLS fit. If WLS and the envelope fit disagree, that is a diagnostic in its own right: either the delay distribution is not stationary (congestion or queueing) or an anchor is wrong.

### Cited Findings
- **Moon, S.B., Skelly, P., Towsley, D. (1999). "Estimation and removal of clock skew from network delay measurements." IEEE INFOCOM 1999, pp. 227–234.** Also UMass CS Tech Report UM-CS-1998-043. [V], from the TR text; the INFOCOM venue and pages come from the search listing. — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
  - Intuition (quoted from the TR): "fit a line that lies under all the data points, but as closely to them as possible." — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
  - Formulation: the constraint that the line lies below every point (delay minus skew-line ≥ 0) defines the feasible region. The objective minimises the sum of vertical distances between the line and the points. — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf); the same description appears in [US patent 6,661,810](https://patents.google.com/patent/US6661810)
  - The intercept estimates offset *plus the fixed (minimum) delay*, not the offset alone. Quoted: the estimate "is actually an estimate of" offset + minimum delay, and the residual is "the variable portion of the end-to-end delay." One-way data alone cannot separate clock offset from fixed path delay. — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
  - Complexity: a 2-dimensional LP is linear time (Dyer 1983; Megiddo 1983). The authors give a simple algorithm that exploits sorted timestamps (Appendix A of the TR). — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
  - Claimed properties: residual delays stay non-negative after skew removal, and the estimation error depends only on delay variability, *not on skew magnitude*. Their simulations showed Paxson's estimator's error growing as skew grew; the LP's did not. — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
  - Failure modes in a real trace: OLS "fails miserably" when an extended congestion period produces large delays. The **piecewise-minimum** method mistakes a period of raised delay for skew. LP and Paxson both stayed correct. — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
  - The clock is modelled as piecewise continuous, to allow for resets (cron-style coarse sync, or backward steps). Section 8 of the TR covers non-constant skew. — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
- **Paxson's algorithm**, as summarised by Moon et al. from Paxson 1997 (PhD thesis) and Paxson 1998: [V] for the summary, [V-cite] for Paxson's originals. — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
  1. Partition the samples into segments and keep the minimum of each segment ("de-noised" one-way transit times, OTTs).
  2. Take the median of all pairwise slopes of the de-noised OTTs to get the trend sign.
  3. Run a cumulative-minima test to check that the trend is not chance.
  4. If the test passes, output the median of pairwise slopes of the cumulative minima as the skew; otherwise output 0.
  - Complexity: O(m²) pairwise slopes for m segment minima, plus a median.
  - Moon et al. note that, according to Paxson, robust line fitting on its own "fails" because OTT variability is high. That is why the minima pre-filter is needed. — [UMass TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
  - Paxson 1998 is generally cited as V. Paxson, "On calibrating measurements of packet transit times," ACM SIGMETRICS 1998. **[V-cite only: Moon et al. cite it as [Pax98]; I did not confirm the exact title or venue.]**
- **Theil–Sen** (median of pairwise slopes; Theil 1950, Sen 1968, *JASA* "Estimates of regression coefficient based on Kendall's tau"). Breakdown point ≈ 29.3% in simple linear regression. **Siegel's repeated median** (Biometrika 1982) takes, for each point, the median of its slopes to all other points, then the median of those medians. Its breakdown point is 50%. — [mblm R package docs](https://search.r-project.org/CRAN/packages/mblm/mblm.pdf); [scikit-learn Theil–Sen example](https://scikit-learn.org/stable/auto_examples/linear_model/plot_theilsen.html); [Wikipedia: Theil–Sen](https://wikipedia.com/wiki/Slope_selection)
- **Zhang, Liu & Xia (2002)**, IEEE INFOCOM: clock synchronisation algorithms for network measurements. Cited as building on Moon et al. A related patent describes a convex-hull formulation. [V-cite]; I did not read the paper. — [Moon PhD thesis listing / patents](https://patents.google.com/patent/US6957357)
- **Huber M-estimator** (Huber 1964, *Ann. Math. Stat.*), **Tukey biweight** (Beaton & Tukey 1974, *Technometrics*) and **RANSAC** (Fischler & Bolles 1981, *CACM* 24(6)). **[UNV: standard references, not fetched this session.]**

### Inferences
- **The Moon LP reduces to a hull lookup, with no LP solver needed.** This is my own derivation from the LP as stated above. Minimising Σ(dᵢ − αtᵢ − β) subject to dᵢ ≥ αtᵢ + β is the same as *maximising α·t̄ + β*, where t̄ is the mean time, subject to the line lying below every point. So the optimal line is the edge of the **lower convex hull** of {(tᵢ, dᵢ)} that spans t = t̄, or the hull vertex at t̄ when t̄ falls on one. Implementation:
  1. Sort by t.
  2. Run Andrew's monotone chain for the lower hull, O(n log n), in pure numpy plus a Python loop.
  3. Find the hull segment containing t̄.
  4. Return its slope and intercept.

  This is deterministic and has no tolerance-dependent iteration. (Zhang/Liu/Xia's convex-hull approach appears to formalise the same thing; [V-cite].)
- **Mapping to forensic anchor pairs.** For an anchor pair (device-local time `L`, reference UTC `R`), let δ = L − R. If delivery delay only ever pushes in one direction, for example device logged at or after the reference event, then δ = offset(t) + delay with delay ≥ 0. The envelope fit applies directly to (R, δ): the lower envelope is offset(t). If the sign runs the other way, for example a reference server logs *after* the device, negate δ or use the upper hull. If the tool already stores per-anchor delay ranges [dmin, dmax], use the following **two-sided feasibility version**. It is the most useful addition, about 1 day.
  - Each anchor gives a strip: δᵢ − dmaxᵢ ≤ α·tᵢ + β ≤ δᵢ − dminᵢ.
  - The feasible (α, β) set is a convex polygon formed by intersecting 2n half-planes. A tool can either clip a bounding box successively with each half-plane (Sutherland–Hodgman on a polygon, O(n·k)), or solve 2-variable LPs.
  - Outputs:
    - (a) **Infeasibility** (empty polygon) proves that the anchors and delay ranges contradict each other under a constant-drift model. This is a hard error, stronger than a BIC preference.
    - (b) For any time t, offset bounds come from min and max of α·t + β over the polygon vertices. These are interval offsets that feed straight into the UTC-interval timestamps, rather than a point estimate with Gaussian σ.
    - (c) A minimal infeasible subset: drop one anchor at a time, as the existing LOO does, until the polygon becomes non-empty. That subset is the set of suspect anchors.
- **Cross-check battery** (about 1 day total, all closed-form or O(n²)):
  - (i) Theil–Sen slope on raw δ;
  - (ii) Paxson-style median of slopes on per-window minima;
  - (iii) repeated median;
  - (iv) lower-hull/LP slope.

  Report the spread among them next to the WLS drift. Flag the case when |WLS − hull| exceeds the hull's feasible slope range. With a few hundred anchors, O(n²) pairwise slopes are trivial in numpy (`np.subtract.outer`, upper triangle, `np.median`).
- **Huber/Tukey IRLS** on the existing WLS is a few lines: iterate weights wᵢ = ψ(rᵢ/s)/(rᵢ/s) with MAD scale s, for a fixed number of iterations, so the result stays deterministic. However, symmetric M-estimators *assume symmetric noise*. With one-sided delays they bias the intercept upward by roughly the mean delay. Use them only after subtracting the known delay midpoint, or treat them only as a slope cross-check.
- **RANSAC** is normally randomised. For determinism, either seed the RNG and record the seed, or better, enumerate all O(n²) anchor pairs exhaustively (cheap at forensic anchor counts of 10s to 1000s), and score each candidate line by the count of anchors whose delay strip it passes through. This "exhaustive consensus" variant is deterministic, and it is a natural detector of *multiple clock regimes* (several consensus lines means several clock steps or zones). That complements the BIC step model.
- Theil–Sen's 29% breakdown and Siegel's 50% mean that if more than about 30% of anchors are wrong (for example a mis-attributed log source), Theil–Sen can fail silently. LOO also fails when several anchors are wrong together. The exhaustive-consensus or hull-infeasibility approach handles correlated wrong anchors better.

### Gaps
- I did not obtain the Moon TR's exact equations (they were lost in PDF extraction) or its Appendix A pseudocode. The hull equivalence above is my derivation, not a quoted result.
- I did not read Paxson 1998 directly. The cumulative-minima test's statistical threshold is unspecified here.
- No source found that evaluates these estimators on *forensic* anchor data (as opposed to network OTT data).

## 2. Interval-based temporal reasoning in forensics (Allen; Gladyshev & Patel 2005; hidden clocks; Schatz, Mohay & Clark 2006)

### Takeaway
The forensic literature bounds an event's time *causally*. If event E must come after A and before B, and A and B have trustworthy times, then E lies in [t(A), t(B)]. The literature also tests explicit *clock hypotheses* (a "hidden" true clock mapped to the recorded clock by an adjustment history) for consistency with the stored timestamps. Allen's 13 relations, extended to uncertain intervals as reliable, possible or impossible, give a clean way to report pairwise orderings between interval timestamps. For *propagation*, though, point-based difference constraints (Section 3) are the tractable core.

### Cited Findings
- **Gladyshev, P. & Patel, A. (2005). "Formalising [Formalizing] event time bounding in digital investigations." *International Journal of Digital Evidence* 4(2).** **[V-cite only: the full text was not retrieved; the UCD repository page returned HTTP 405.]** — citation via [Willassen 2008, IFIP chapter](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7); [UCD repository record](https://researchrepository.ucd.ie/entities/publication/4263b040-0f09-4bc5-9cac-695bb31f366d)
  - As summarised by Willassen: Gladyshev "studied the use of causality properties to establish a time period during which an event may have occurred." Time bounds can be established when an event of unknown time "is causally preceded and succeeded by events whose times of occurrence are known." Gladyshev also proposed an extended *happened-before* definition for investigations. — [Willassen 2008](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7) (as surfaced in search snippets)
  - Willassen criticises it: the happened-before definition relies on terms such as "usual course of business," which are open to interpretation. — [Willassen 2008](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7) (search snippet)
  - Do not confuse this with Gladyshev & Patel 2004, "Finite state machine approach to digital event reconstruction," *Digital Investigation*, which back-traces FSM transitions from the observed final state. — [SoK, Breitinger et al. 2025](https://arxiv.org/html/2504.18131v1)
- **Schatz, B., Mohay, G., Clark, A. (2006). "A correlation method for establishing provenance of timestamps in digital evidence." *Digital Investigation* 3(S), pp. 98–107 (DFRWS USA 2006).** [V-cite]; I read only the abstract listing.
  - It infers how a computer's clock *behaved over a period* by correlating its local timestamps with timestamps from another source. — [DFRWS listing](https://dfrws.org/presentation/a-correlation-method-for-establishing-provenance-of-timestamps-in-digital-evidence/)
  - The SoK cites it for skew caused by network propagation delay, and for the difficulty of correlating sources across unsynchronised environments. — [SoK 2025](https://arxiv.org/html/2504.18131v1)
  - **[UNV]:** Schatz et al. are generally described as correlating browser-history timestamps against the timestamps of server-generated web content, and as observing Windows clock drift and SNTP behaviour empirically. I did not verify this in the text.
- **Willassen, S.Y. (2008). "Hypothesis-based investigation of digital timestamps." *Advances in Digital Forensics IV* (IFIP WG 11.9), Springer, ch. 7.** [V-cite], from the abstract and snippets. This is the "hidden clock" formalism.
  - The model formalises clock hypotheses as historical clock adjustments, then tests each hypothesis for consistency with stored timestamps. It gives two consistency tests that do not need external timestamps, within Carrier's hypothesis-based investigation framework. — [Springer chapter](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7)
  - Follow-up work: Willassen, "Timestamp evidence correlation by model based clock hypothesis testing," e-Forensics 2008 / ICST. It models the actions that affect timestamps, so that accepting a clock hypothesis establishes event times in civil time. — [EUDL](https://eudl.eu/doi/10.4108/e-forensics.2008.2637). The 2009 journal version is "A model based approach to timestamp evidence interpretation," *IJDCF*. — [IRMA listing](https://www.irma-international.org/chapter/model-based-approach-timestamp-evidence/52847/)
  - **[UNV, from memory of the paper]:** the core test is that, under a hypothesised clock-adjustment function C(t), events known to be causally ordered (for example sequentially allocated record numbers) must carry translated timestamps in the same order. The two tests are, roughly, a check that the ordering is monotone and a check against the creation-ordering constraints.
- **Allen, J.F. (1983). "Maintaining knowledge about temporal intervals." *CACM* 26(11).** Defines 13 mutually exclusive basic relations. An uncertain pair is described by a disjunction of basic relations. SparQ is an existing reasoner. — [Wikipedia: Allen's interval algebra](https://en.wikipedia.org/wiki/Allen%27s_interval_algebra) (venue [UNV] beyond Wikipedia)
- **Sekino, T. (2019/2020). "Data description and retrieval using periods represented by uncertain time intervals," arXiv:1905.04611.** [V]
  - An uncertain interval is the set of determinate intervals whose begin lies in a range and whose end lies in a range.
  - The **possible interval** runs from earliest begin to latest end. The **reliable interval** runs from latest begin to earliest end, and exists only if latest begin ≤ earliest end.
  - Each of Allen's 13 relations between two uncertain intervals is **reliable** (true for all instantiations), **impossible** (true for none) or **possible** (true for some).
  - Because exactly one basic relation holds for any determinate pair: a pair reliable for one relation is impossible for the other 12; a pair possible for only one relation is effectively reliable for it; and a pair may be possible for all 13.
  - The paper's Appendix Table 1 gives the endpoint conditions for all 13 relations.
  - Source: [arXiv 1905.04611](https://arxiv.org/pdf/1905.04611)
- A DFRWS 2024 paper proposes a "hyper timeline": a rich *partial order* rather than a flat total order. It allows ordering events that have no timestamps and helps expose timestamp inconsistencies such as tampering. [V-cite, from a search snippet; authors not confirmed, likely from the Augsburg group; the server refused connection.] — [Augsburg OPUS PDF](https://opus.bibliothek.uni-augsburg.de/opus4/files/117550/117550.pdf)
- The SoK (Breitinger, Studiawan & Hargreaves, DFRWS USA 2025) lists open gaps: how uncertainty propagates through the pipeline (Research Gap 1); automated timeline verification, "out-of-sequence (irregularities found) or likely correct" (Sec. 9.3); and distinguishing clock misconfiguration from tampering (Sec. 7.1). It cites Vanini et al. 2024 on **time anchors**, meaning artefacts that carry internal and external timestamps, with anomaly search around them. — [arXiv 2504.18131](https://arxiv.org/html/2504.18131v1)
- A 2026 SoK on host-based intrusion detection notes that path consistency is *not complete* for arbitrary interval-algebra networks. [V-cite, snippet only] — [arXiv 2610.35151](https://arxiv.org/pdf/2610.35151)

### Inferences
- **Pairwise relation reporter** (about ½ day). With UTC intervals [lo, hi] for instantaneous events, only before, equal and after matter. Rules:
  - "A before B" is reliable if hi_A < lo_B;
  - "A before B" is possible if lo_A < hi_B;
  - otherwise "A before B" is impossible.

  For duration events (begin and end each an interval, for example a session), apply Sekino's 13-relation table. The investigator-facing value is a three-state ordering label: certainly / possibly / never before.
- **Causal bounding (Gladyshev style).** It falls out exactly as shortest-path propagation in Section 3. "Reply after message" gives t(reply) − t(msg) ≥ 0, or ≥ g if a minimum latency is known. "Modified not before created" gives t(mod) − t(create) ≥ 0. "Record N+1 after record N" (sequence numbers, USN, event-log RecordID, SQLite rowid with AUTOINCREMENT) gives a chain. Each event's interval then tightens to the intersection of its own interval with the interval implied by its predecessors' lower bounds and its successors' upper bounds.
- **Hidden-clock hypothesis testing (Willassen style).** It can be encoded in the same constraint graph. Give each device a constant-offset node O_d (see Section 3). A hypothesis such as "clock stepped −1 h at record 5000" becomes a second node O_d′, with records after 5000 attached to it. The hypothesis is *consistent* iff the graph has no negative cycle. This turns the existing BIC step and zone *model selection* into an added *hard feasibility* test. BIC can prefer a model that is in fact infeasible against the ordering evidence. The feasibility test catches that.
- **Pitfall:** filesystem "created ≤ modified" is **not** a valid causal constraint in practice. On NTFS, copying a file typically keeps the source's modification time and gives a new creation time, so creation > modification. Archive extraction and timestomping (for example `SetFileTime`) break it too. **[UNV: widely documented in practitioner literature (SANS timeline posters), but not fetched this session.]** Encode such rules as *soft* or provenance-gated constraints. A violation is evidence of copy, extraction or tampering, not a reason to tighten bounds.

### Gaps
- I could not read the full text of Gladyshev & Patel 2005, so I have no exact formalism (their notation, the formal happened-before definition, or a worked example). The content here comes second-hand via Willassen.
- Schatz, Mohay & Clark 2006: methods, data sources and quantitative findings on drift are unverified.
- The details of Willassen's two consistency tests are unverified ([UNV]).
- The "hyper timeline" DFRWS 2024 paper and Vanini et al. 2024 (time anchors): I could not access the full texts or confirm the author list.

## 3. Causality-violation detection and bound propagation via difference constraints (STN, Bellman–Ford, Floyd–Warshall)

### Takeaway
Represent every event time as a node and every bound as a difference constraint xⱼ − xᵢ ≤ w. The system is consistent **iff the distance graph has no negative cycle**. Shortest-path distances from a zero node give each event's tightest feasible interval [−d(i,0), d(0,i)]. A negative cycle, recovered from predecessor pointers, is a minimal human-readable explanation of a causality violation. Constant device offsets fit the same formalism as extra nodes. This takes about 1 day to implement in numpy, with Bellman–Ford for sparse graphs or Floyd–Warshall for n up to about 2–3k.

### Cited Findings
- **Dechter, R., Meiri, I., Pearl, J. (1991). "Temporal constraint networks." *Artificial Intelligence* 49, 61–95.** [V], from the full-text reprint. — [UCLA reprint](https://ftp.cs.ucla.edu/pub/stat_ser/r113-L-reprint.pdf)
  - An STP has a single interval per constraint. Its **distance graph** has an edge i→j of weight aᵢⱼ representing Xⱼ − Xᵢ ≤ aᵢⱼ. An interval constraint a ≤ Xⱼ − Xᵢ ≤ b gives edge i→j weight b and edge j→i weight −a.
  - **Theorem 3.1** (attributed to Shostak; Liao & Wong; Leiserson & Saxe): an STP is consistent iff its distance graph has no negative cycles. The proof: summing inequalities around a negative cycle gives X − X < 0.
  - **Corollary 3.4:** the feasible values of Xᵢ are exactly [−d_{i0}, d_{0i}], where X₀ is the reference (time-zero) node.
  - **Theorem 3.3:** a consistent STP is decomposable relative to its d-graph. Any value in a variable's minimal domain extends to a full solution. Variables can be assigned one by one, without backtracking, in O(n²) once the d-graph is built.
  - The d-graph is the **minimal network**.
  - Build it with Floyd–Warshall in O(n³). Detect a negative cycle by checking the sign of the diagonal d_ii.
  - **Theorem 5.2:** path consistency (PC-1) on an STP is identical to Floyd–Warshall on its distance graph.
  - **Theorem 5.11:** directional path consistency (DPC) halts with failure iff the network is inconsistent, which gives a cheaper consistency check.
  - **Theorem 4.1** (Davis): general TCSPs, meaning disjunctive constraints with two or more intervals per edge, are NP-hard. They are solved by enumerating or backtracking over STP labelings, O(n³kᵉ).

### Inferences
Concrete algorithm, ready to implement (deterministic; numpy plus a Python loop).

1. **Nodes.** Node 0 = UTC origin z. One node per event e. Optionally one node per device-clock regime, O_d = −offset_d, for a constant-offset model.
2. **Edges.** An edge u→v with weight w means x_v − x_u ≤ w.
   - Event with a UTC interval [lo, hi] after the current correction: z→e weight hi; e→z weight −lo.
   - **Raw local timestamp under a constant offset (key trick).** With UTC = local + O_d, the constraint is x_e − O_d ∈ [L_e, L_e + res_e]. So add O_d→e weight L_e + res_e, and e→O_d weight −L_e. Device offsets become *jointly solved* with the causal constraints, while everything stays a difference constraint.
     - Anchor pairs bound O_d relative to z: an anchor with reference time R and one-sided delay range [dmin, dmax] gives bounds on x_e − z. The anchor event also links to O_d through its local time.
     - Drift (multiplicative) breaks the difference structure. Fix drift from the existing WLS or hull fit, apply it to the local times, then solve. Alternatively, approximate drift by one O_d node per time segment.
   - **Happens-before a → b with minimum gap g ≥ 0** (reply after message, sequence-number order, child process after parent): b→a weight −g, which encodes x_a − x_b ≤ −g.
   - **Maximum gap G** (for example an auto-save within 60 s of an edit): a→b weight G.
   - **Simultaneity within ε** (the same event seen in two logs): both directions, weight ε.
3. **Consistency and tightening.**
   - **Sparse graphs** (the usual case: E ≈ a few × n). Run Bellman–Ford from z to get d(z,e) = **latest possible time** of e. Run it on the reversed graph to get d(e,z), so **earliest possible time** = −d(e,z). Complexity O(V·E).
     - Vectorise each relaxation pass over the numpy edge arrays (`np.minimum.at(dist, dst, dist[src] + w)`).
     - Iterate until there is no change, capped at V passes.
     - Bounds only ever shrink, so the output is the minimal interval of Dechter et al. Corollary 3.4.
   - **Dense or all-pairs.** Floyd–Warshall, vectorised per pivot k: `D = np.minimum(D, D[:,k:k+1] + D[k:k+1,:])`. O(n³) total, feasible for n ≲ 2–3k in float64. It gives the minimal *pairwise* separations (the tightest bounds on x_b − x_a for every pair). Investigators can then answer "at least how long between A and B?"
   - **Negative cycle.** It shows up as a relaxation still succeeding on pass V (Bellman–Ford), or as D[i,i] < 0 (Floyd–Warshall).
     - To extract it, take a vertex updated on pass V, walk predecessor pointers V steps to land inside the cycle, then follow the pointers until a vertex repeats.
     - Report the cycle's edges with their provenance (which artefact or rule produced each).
     - The cycle weight, −Δ, is the minimum total relaxation needed to restore consistency. For example "a timestamp would have to be 3,600 s earlier" points to a zone error.
4. **Repair and diagnosis.**
   - All violations: iteratively find a cycle, record it, and temporarily remove its *least-trusted* edge (lowest provenance class) until the graph is consistent. This greedy loop is deterministic with a stable tie-break.
   - The result is a set of conflict explanations. It complements the existing LOO, because a cycle points to the *specific chain* of constraints in conflict, which can mix anchors, causal rules and raw timestamps.
   - A true minimum-cost feedback-edge set is NP-hard in general, so keep it greedy and say so in the report.
5. **Output per event:** original interval, tightened interval, which constraints tightened it (the predecessor on the shortest path, as an audit trail), and a flag if the event lies on a reported cycle. Rerunning the analysis with only HARD-provenance edges, then with HARD plus SOFT edges, shows how much each tier of assumptions contributes.
6. **Incremental option.** When an investigator adds a single edge u→v of weight w, the graph is inconsistent iff d(v,u) + w < 0. Otherwise, update bounds with a Dijkstra-style pass using potentials (Johnson reweighting by the current feasible solution). This is optional; a rerun is fine at forensic scales.

- Disjunctive constraints such as "A before B OR B before A", "either zone +5:30 or UTC", or alternative clock hypotheses make the problem a TCSP, which is NP-hard (Dechter et al. Theorem 4.1). Practical approach: keep a small number k of hypothesis edges and enumerate 2ᵏ STP labelings for small k, or backtrack. Report which labelings are consistent; the union of their minimal networks is the answer (Theorem 4.2). This is the formal version of Willassen-style hypothesis testing.
- Numerical determinism: use integer nanoseconds or microseconds (int64) rather than floats. Then cycle detection has no tolerance issues, and results are bit-reproducible.

### Gaps
- I found no forensic paper that explicitly implements an STN or Bellman–Ford over artefact timestamps with negative-cycle explanations. This application appears to be novel engineering built on well-established theory; I found no source either confirming or refuting prior use.
- I did not retrieve the Bellman–Ford, Johnson and Floyd–Warshall originals. These are standard (CLRS) but [UNV] as sources here.

## 4. Pitfalls and expected value for investigators

### Takeaway
The biggest risks come from bad *constraints*, not bad algorithms. Rules such as "created ≤ modified" are often false (copies, extraction, timestomping). One-sided-delay estimators are fooled by non-stationary delay. Timestamp granularity and zone ambiguity need explicit width in the intervals. The payoff is auditable outputs: hard proofs of inconsistency (an empty feasibility polygon or a negative cycle with its provenance chain) and tightened event intervals with a recorded justification. These are easier to defend than point estimates.

### Cited Findings
- One-way measurements cannot separate clock offset from fixed delay. The lower-envelope intercept estimates offset plus minimum delay. — [Moon et al. TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
- Extended congestion (non-stationary delay) fools the piecewise-minimum estimator and OLS, which absorb the raised delay as apparent skew. — [Moon et al. TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
- Clocks can be reset abruptly, including backward, for example by coarse cron-based sync, so the clock model must be piecewise. — [Moon et al. TR](https://web.cs.umass.edu/publication/docs/1998/UM-CS-1998-043.pdf)
- Happened-before definitions that rest on terms like "usual course of business" are open to interpretation. — [Willassen 2008](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7)
- Correlation-based clock inference only works where data from other clocks exists and the investigator has legal access to it. — Willassen 2008, via search snippet — [Springer](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7)
- Distinguishing deliberate clock or zone tampering from accidental misconfiguration is an open challenge. Uncertainty propagation and automated timeline verification are listed research gaps. — [SoK 2025](https://arxiv.org/html/2504.18131v1)
- Non-constant drift affects the ordering of concurrent events (Becker, Rabenseifner & Wolf 2008, IEEE Cluster). — cited in [SoK 2025](https://arxiv.org/html/2504.18131v1)
- Theil–Sen breaks down beyond about 29% contamination (repeated median: 50%). — [mblm docs](https://search.r-project.org/CRAN/packages/mblm/mblm.pdf)
- General multi-interval temporal networks are NP-hard, and path consistency is not complete for them. — [Dechter et al. 1991](https://ftp.cs.ucla.edu/pub/stat_ser/r113-L-reprint.pdf), Theorem 4.1 and Example 5.5

### Inferences
- **Constraint provenance is mandatory.** Tag every edge HARD (logical necessity, such as a reply after its message or monotonic sequence numbers), SOFT (usual behaviour, such as "created ≤ modified" or "app writes log after action"), or HYPOTHESIS. Tighten bounds only with HARD edges by default. Report SOFT violations as *findings*, since they are possible copy, tampering or extraction indicators, rather than errors.
- **Circularity risk.** If anchors calibrate O_d and the same events also act as causal evidence, a wrong anchor can "explain away" a real violation. Keep anchor edges in their own provenance class. Rerun without them to check that each conclusion is robust.
- **Resolution:** encode granularity as interval width (for example FAT mtime 2 s; some logs record seconds only), or the STN will report false violations between near-simultaneous events. **[UNV: the specific per-filesystem resolutions need checking against a reference.]**
- **Zone and DST:** a 3,600 s or 1,800 s or 19,800 s cycle weight is a strong signature of a zone or DST error. Tag cycle weights near common zone offsets in reports.
- **Over-tightening:** narrow intervals produced by a wrong HARD rule look authoritative. Always output the justification chain (shortest-path predecessors) so an examiner can challenge it.
- **Expected value:**
  1. Automatic detection of internally inconsistent evidence, with a minimal explanation: a negative cycle or an infeasible anchor polygon.
  2. Bounds on undated or poorly dated events from causal neighbours (the Gladyshev bounding).
  3. Device offsets with honest interval uncertainty that respects one-sided delays.
  4. Formal accept or reject of clock hypotheses (Willassen) on top of BIC.
  5. Three-state ordering statements (certainly, possibly or never before) that suit testimony.

  All of these are deterministic, explainable and cheap (O(VE) or O(n log n)) at typical case sizes.

### Gaps
- I found no empirical forensic study quantifying how often SOFT rules (for example creation ≤ modification) are violated in benign data.
- I found no published benchmark comparing robust skew estimators on forensic (non-network) anchor sets.
- I could not retrieve the full texts of Gladyshev & Patel 2005, Schatz et al. 2006 or Vanini et al. 2024; any detailed claim about them beyond what is marked [V-cite] above should be checked before you cite it.
