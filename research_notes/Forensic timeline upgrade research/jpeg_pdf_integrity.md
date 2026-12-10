# Structural (non-ML) JPEG and PDF integrity forensics: papers and upgrade ideas for an offline checker

> **Status: research cut short.** The web tools hit a usage limit after about 7 calls. Items marked **[V]** were checked against a search result or primary page during this session. Items marked **[U]** come from the researcher's prior knowledge and were not re-checked here. Verify the DOI or URL of every [U] item before citing it in user-facing output.

## JPEG: Which structural, deterministic techniques (quantisation provenance, double compression, thumbnails, EXIF/MakerNote, messaging-app fingerprints) can be implemented cheaply and explainably?

### Takeaway
The best-supported cheap upgrades extend what the checker already does into a full header signature, following Kee, Johnson & Farid 2011: quantisation tables, Huffman tables, thumbnail parameters and the EXIF/IFD layout are hashed together and compared against a reference list. Double-JPEG periodicity checks and social-network fingerprint rules (Giudice et al. 2017) can be added deterministically, but only as REVIEW-level evidence. Normal recompression by phones, editors and apps is extremely common, so these signals cannot support an "Anomalous" verdict alone.

### Cited Findings
- **Kee, Johnson & Farid (2011), "Digital Image Authentication From JPEG Headers", IEEE TIFS 6(3):1066-1075, DOI 10.1109/TIFS.2011.2128309 [V].** The paper builds a camera signature from the quantisation tables, Huffman codes, thumbnail properties and EXIF format. It was validated on more than 1.3 million images from 33 manufacturers and 773 camera and phone models. — [MIT CSAIL page](https://people.csail.mit.edu/kimo/publications/jpeg); [PDF (Farid)](https://farid.berkeley.edu/downloads/publications/tifs11a.pdf); [dblp](https://dblp.uni-trier.de/rec/journals/tifs/KeeJF11.html)
- **Kee & Farid, SPIE 2010 (thumbnail authentication) [title from memory, URL V].** The author-hosted file spie10a.pdf appeared in the same search. From memory, it is "Digital image authentication from thumbnails" (SPIE Media Forensics and Security 2010). It models how each camera's pipeline produces the EXIF thumbnail (crop, resize, filter, its own quantisation) and flags a thumbnail that the claimed camera's model could not have produced. — [PDF](https://farid.berkeley.edu/downloads/publications/spie10a.pdf)
- **Giudice, Paratore, Moltisanti & Battiato (2017), "A Classification Engine for Image Ballistics of Social Data", ICIAP 2017, LNCS 10485, pp. 625-636, DOI 10.1007/978-3-319-68548-9_57 [V].** Features are the filename pattern, image size, metadata and JPEG compression information. Classifiers are k-NN and decision trees. Reported accuracy is 96% for the platform and 97.69% for the upload method, on 2,720 images. The decision-tree and feature-rule nature makes the approach portable to explicit rules. — [arXiv 1610.06347](https://arxiv.org/pdf/1610.06347); [UNICT IPLab page](https://iplab.dmi.unict.it/DigitalForensics/social_image_forensics)
- **Lukáš & Fridrich (2003), "Estimation of Primary Quantization Matrix in Double Compressed JPEG Images", DFRWS 2003 [V, metadata only].** The paper identifies characteristic DCT-histogram features of double compression (periodic gaps and peaks in per-coefficient histograms). It then estimates the first quantisation matrix. Its best estimator was a neural network, which is outside scope; the histogram-feature part is deterministic. — [abstract record](https://micrological.appspot.com/static/cl/bibliography/abstract/lukavs2003epq.html)
- **Galvan, Puglisi, Bruna & Battiato (2014), "First Quantization Matrix Estimation From Double Compressed JPEG Images", IEEE TIFS [U for exact details; URL seen in search].** This is an analytic (non-ML) estimator of the first-compression quantisation matrix. — [PDF](https://www.dmi.unict.it/battiato/download/TIFS_20124_06832518.pdf)
- **Farid (2006), "Digital Image Ballistics from JPEG Quantization", Dartmouth TR2006-583 [U].** Quantisation tables differ across camera makes and software, so they partly identify the source. Many devices share libjpeg's IJG-scaled tables, which limits how far a table can pin down a device. (Not re-verified this session.)
- **Bianchi & Piva (2012), IEEE TIFS [U].** Two papers: "Image forgery localization via block-grained analysis of JPEG artifacts" (TIFS 7(3)) and "Detection of non-aligned double JPEG compression based on integer periodicity maps" (TIFS 7(2)). They give a statistical model of DCT-coefficient periodicity for aligned and non-aligned double JPEG. The core is a closed-form likelihood plus EM, so no trained network is needed.
- **Popescu & Farid (2004), "Statistical Tools for Digital Forensics", Information Hiding workshop [U].** Double quantisation leaves periodic artefacts in the Fourier transform of DCT-coefficient histograms. This is the classic deterministic double-JPEG test.
- **Mullan, Riess & Freiling (2019), "Forensic source identification using JPEG image headers: The case of smartphones", DFRWS EU 2019 / Digital Investigation 28 [U].** On iPhones, JPEG header contents (quantisation and Huffman tables, EXIF layout) change with the iOS version and the app used. A header fingerprint therefore identifies the "software pipeline" rather than just the camera.
- **Phan, Boato, De Natale et al. (2019), "Tracking multiple image sharing on social networks", ICASSP 2019 [U]**, and **Pasquini, Amerini & Boato (2021), "Media forensics on social media platforms: a survey", EURASIP J. Information Security [U].** These cover multi-hop sharing chains (Facebook, Flickr, Twitter, WhatsApp, Telegram). The features used are largely DCT histograms and metadata, but the reported classifiers are learned.
- **Agarwal & Farid (2017), "Photo forensics from JPEG dimples", IEEE WIFS [U].** Some camera JPEG encoders leave a weak, periodic 8x8 "dimple" artefact that is deterministic to measure. Its absence or presence can be checked against the claimed device. This is a candidate future upgrade, not a priority.

### Inferences (upgrade ideas, ranked by value per effort)

**J1. Full JPEG header signature (extends the existing quantisation-table check).**
- **What it does:** Hashes these together:
  - DQT tables, with their order and precision
  - DHT tables, and whether they match the four standard Annex K tables or are "optimised"
  - SOF type (baseline or progressive)
  - chroma subsampling (4:4:4, 4:2:2 or 4:2:0) from the SOF component sampling factors
  - restart interval (DRI)
  - APP-segment sequence (APP0 JFIF, APP1 EXIF, APP1 XMP, APP2 ICC/MPF, and so on)
  - EXIF IFD tag-set and order
  - thumbnail presence and dimensions

  The signature is compared with a curated make/model/software table.
- **Paper basis:** Kee, Johnson & Farid 2011; Mullan et al. 2019 [U].
- **Explainable output:** for example, "EXIF says Make=Apple, Model=iPhone 13, but the header signature matches the libjpeg/Photoshop family. Expected Apple tables and Huffman layout."
- **False-alarm risk:** Moderate.
  - Firmware and OS updates change signatures, so an unknown signature must be INCONCLUSIVE, never ANOMALOUS.
  - A mismatch with an explicit Software tag (for example "Adobe Photoshop") is expected editing. Report it as "re-saved by X" (REVIEW), not as tampering.
- **Test with synthetic files:** Save the same raster with Pillow using different quality, `subsampling=` and `optimize=True/False` settings, and check the signature changes. Transplant a camera's EXIF block onto a Pillow-saved file and expect a mismatch.
- **Effort:** 2-4 days for the parser (pure Python marker walk). The reference database is the long tail.

**J2. Quality-factor estimation from the quantisation tables.**
- **What it does:** Finds the IJG quality Q (1-100) that best reproduces DQT using the libjpeg scaling formula, and reports the exact-match flag and residual error.
  - An exact IJG match points to libjpeg-family software, an app or a web pipeline. Many cameras and phones use non-IJG custom tables.
  - The Q value helps app fingerprinting, for example WhatsApp's characteristic re-encode quality.
- **Paper basis:** Farid 2006 [U]; Kee et al. 2011.
- **False-alarm risk:** Low. This is descriptive and should feed other rules, not a verdict itself.
- **Test:** Pillow `quality=q` for q in 1..100 must round-trip exactly.
- **Effort:** about 0.5 day.

**J3. Deterministic double-JPEG test (aligned).**
- **What it does:**
  1. Decode the DCT coefficients. Pillow does not expose them; options are a small pure-Python Huffman decoder, or the optional `jpegio` package if allowed.
  2. For low-frequency AC modes, build histograms of quantised coefficients.
  3. Measure periodicity: run an FFT of the histogram and look for peaks at non-DC frequencies, or count "empty bins" (bins that are zero but whose neighbours are populated).
  4. Optionally estimate the primary quantisation step per mode with Lukáš & Fridrich style histogram fitting.
- **Paper basis:** Popescu & Farid 2004 [U]; Lukáš & Fridrich 2003; Bianchi & Piva 2012 [U]; Galvan et al. 2014.
- **False-alarm risk: HIGH in the semantic sense.** Double compression is the normal state of any shared, edited or re-saved photo.
  - It must map to "re-compressed at least once (estimated primary Q≈X)" at REVIEW/INCONCLUSIVE level, never to tampering.
  - The test is unreliable when the second Q is lower than the first, and when the image is resized or cropped (non-aligned).
  - Treat it as a timeline and provenance hint.
- **Test:** Pillow-save at Q1, re-open and save at Q2, for a grid of (Q1, Q2). Also include single-compressed controls and a cropped-by-3-px non-aligned case, which should come out "undetermined", not "single".
- **Effort:** 4-7 days, mostly the coefficient decoder. About 1 day if `jpegio` is acceptable.

**J4. Thumbnail vs main-image consistency.**
- **What it does:**
  - Compare the thumbnail aspect ratio with the main image (allowing for orientation). If the aspect differs by more than 2% beyond known camera crop behaviour, flag it.
  - Downscale the main image to thumbnail size and compute a normalised mean absolute difference or SSIM (pure numpy). Large content divergence is a classic sign that the main image was edited while the camera thumbnail was preserved.
  - Compare the thumbnail's own quantisation tables with the expected camera thumbnail tables (Kee & Farid 2010 idea).
- **Paper basis:** Kee & Farid SPIE 2010; Kee et al. 2011 (thumbnail as part of the signature).
- **False-alarm risk:**
  - Some phones generate thumbnails with letterboxing or black bars. Some editors regenerate the thumbnail, so thumbnail and image agree but the camera signature is lost.
  - A missing thumbnail is common after app re-encode. Report it as INSUFFICIENT_DATA for this sub-check.
- **Test:** Edit the main image (paste a rectangle) with Pillow while copying the original EXIF bytes, including the thumbnail, unchanged. Expect divergence above threshold. An unedited control must pass.
- **Effort:** 1-2 days (ExifTool `-b -ThumbnailImage` is already in use).

**J5. EXIF/MakerNote internal-consistency rules.**
- **What it does:** Deterministic cross-field checks:
  - Software tag present, or ModifyDate ≠ DateTimeOriginal
  - SubSecTime and OffsetTime fields consistent with each other
  - MakerNote present and parseable for the claimed Make; editors and apps often strip or corrupt MakerNotes
  - EXIF PixelXDimension/YDimension equal to the SOF dimensions
  - Orientation tag consistent with the thumbnail
  - GPS timestamp (UTC) vs DateTimeOriginal plus OffsetTime
  - the "XMP CreatorTool / photoshop:History / xmpMM:History" chain
- **Paper basis:** Kee et al. 2011 (EXIF format as part of the signature); Giudice et al. 2017 (metadata features).
- **False-alarm risk:** Low to moderate. Many legitimate tools rewrite EXIF, so each rule should output a named, explained REVIEW item.
- **Test:** Craft EXIF with piexif or ExifTool writes on synthetic JPEGs.
- **Effort:** 2-3 days.

**J6. Rule-based social/messaging-app fingerprint table (generalising the existing WhatsApp check).**
- **What it does:** Converts the Giudice et al. feature set into explicit rules per platform (WhatsApp, Telegram, Facebook, Instagram, Signal, Twitter/X):
  - filename regex (for example `IMG-YYYYMMDD-WA####.jpg`)
  - maximum long-side dimension (resize caps)
  - IJG Q estimate
  - subsampling
  - progressive vs baseline
  - metadata stripping pattern (EXIF removed, JFIF only, ICC retained or not)
  - Huffman optimisation
- **Output:** "consistent with re-encode by Platform X". This is **REVIEW, not Anomalous**, and it should explain that original-camera checks (J1, J4) then become INCONCLUSIVE rather than failing.
- **Paper basis:** Giudice et al. 2017; Phan et al. 2019 [U]; Pasquini et al. 2021 [U].
- **False-alarm risk:**
  - Platforms change their pipelines often, so rules must be versioned and dated.
  - Pillow and many CMSs produce similar JFIF-only outputs, so a match is "consistent with", never "proves".
- **Test:** Synthetic simulation with Pillow (resize to the cap, the platform's Q, strip EXIF) for the rule logic. Real-platform samples need to be collected manually; public datasets exist from UNICT (the social_image_forensics page) and the VISION dataset [U].
- **Effort:** 2 days for the engine. The rule table needs ongoing maintenance.

**J7. Container-level structural checks (cheap additions to the existing marker-order check).**
- trailing data after EOI (appended payloads or a second JPEG)
- multiple SOI/EOI pairs, which is legitimate for MPF/depth maps, so check the APP2 MPF index offsets
- APPn segment lengths that do not tile the file
- duplicate DQT tables
- **Effort:** under 1 day. False-alarm risk is low if MPF and Apple/Google gain-map secondary images are whitelisted.

### Gaps
- The full texts of Farid 2006, Bianchi & Piva 2012, Popescu & Farid 2004, Mullan et al. 2019, Phan et al. 2019 and Agarwal & Farid 2017 could not be fetched (tool usage limit). Their details above are from prior knowledge and need verification.
- No verified current (2024-2026) public specification of WhatsApp/Telegram re-encode parameters was found. These change over time and must be measured empirically.
- No source was found that gives the false-positive rate of deterministic double-JPEG periodicity tests on modern smartphone images.
- The NIST Media Forensics Challenge (MFC) datasets were not checked this session. Note them only as an evaluation resource; they are largely aimed at ML methods.

## PDF: What structural checks detect incremental-update, shadow and certification attacks, and what supports metadata/producer analysis and revision recovery?

### Takeaway
The Ruhr-Uni Bochum line of work (CCS 2019, NDSS 2021, IEEE S&P 2021) shows that a /ByteRange covering everything up to the signature is not enough. Spec-compliant incremental updates appended after signing can hide or replace content (shadow attacks) or add annotations and extra signatures to certified documents (Evil Annotation and Sneaky Signature attacks). The checker can detect these deterministically with a per-revision object diff: classify every object added or changed after the last signed revision, and compare it against what the DocMDP permission level allows.

### Cited Findings
- **Mladenov, Mainka, Meyer zu Selhausen, Grothe & Schwenk (2019), "1 Trillion Dollar Refund – How To Spoof PDF Signatures", ACM CCS '19, DOI 10.1145/3319535.3339812 [V].**
  - Three attack classes: Universal Signature Forgery (USF), Incremental Saving Attack (ISA) and Signature Wrapping Attack (SWA).
  - 21 of 22 desktop viewers were vulnerable.
  - ISA appends a *malformed* incremental update (missing or unclosed objects) that the validator fails to flag.
  - [Paper](https://pdf-insecurity.org/download/paper-pdf-signatures-ccs2019.pdf); [Unpaywall/DOI](https://unpaywall.org/10.1145%2F3319535.3339812)
- **Mainka, Mladenov & Rohlmann (2021), "Shadow Attacks: Hiding and Replacing Content in Signed PDFs", NDSS 2021 [V].**
  - Three variants: hide, replace, and hide-and-replace.
  - The attacker plants (invisible) content *before* signing, then reveals or swaps it with a standard-compliant incremental update *after* signing.
  - 16 of 29 viewers were vulnerable, including Adobe Acrobat and Foxit.
  - The authors released PDF-Attacker and a detection tool, PDF-Detector.
  - Unlike ISA, these updates are well-formed, so a "malformed xref" check alone misses them.
  - [Paper](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf); [NDSS page](https://ndss-symposium.org/ndss-paper/shadow-attacks-hiding-and-replacing-content-in-signed-pdfs)
- **Rohlmann, Mladenov, Mainka & Schwenk (2021), "Breaking the Specification: PDF Certification", IEEE S&P 2021, pp. 1485-1501 [V].**
  - Covers certification (DocMDP) signatures.
  - **Evil Annotation Attack (EAA):** adding annotations that certification permissions allow (P2/P3), but that carry visible content altering the page, changed content in 15 of 26 viewers.
  - **Sneaky Signature Attack (SSA):** adding a signature field or widget whose appearance overlays content worked in 8 viewers.
  - The paper proposes countermeasures and specification fixes. The Register reports the alterations "can be discovered later when the PDF files are compared".
  - [CASA PDF](https://casa.rub.de/fileadmin/img/Publikationen_PDFs/2021_Breaking_the_Specification_PDF_Certification_Publication_ClusterofExcellence_CASA_Bochum.pdf); [NDS page](https://www.nds.ruhr-uni-bochum.de/research/publications/breaking-specification-pdf-certification); [Vulnerability report](https://www.nds.rub.de/media/nds/veroeffentlichungen/2021/05/25/Vulnerability-Report_Attacks-on-PDF-Certification_V2.pdf); [The Register](https://www.theregister.com/2021/05/26/pdf_certificate_flaw/)
- **PDF metadata, producer analysis and revision-recovery forensic papers:** none were verified this session (tool limit). Candidates to verify:
  - Adhatarao & Lauradoux, "Robust PDF files forensics using coding style" (IFIP SEC 2022) [U]. Producer software is identified from the serialisation "coding style": object ordering, whitespace, xref layout and the `/Producer` string.
  - The same authors' work on PDF metadata leaks of personal data [U].

### Inferences (upgrade ideas)

**P1. Per-revision object diff ("what changed after the signature").**
- **What it does:**
  1. Split the file at each `%%EOF` / `startxref`, so revision k = bytes [0, end_k].
  2. Parse each revision with pikepdf/pypdf opened on the truncated bytes, or parse the xref sections directly.
  3. For every object number, record which revision last defined it.
  4. For each signature, find the revision whose end equals `ByteRange[2]+ByteRange[3]`. List every object that was **added or redefined in later revisions**, classified by type: Page, Contents stream, XObject, Font, Annot (with Subtype), AcroForm/Field, Catalog, /Perms, DSS/VRI, Metadata.
- **Output example:** "Signature 1 covers revision 2 of 4. After signing: 1 page content stream replaced (obj 12), 2 FreeText annotations added."
- **Paper basis:** CCS 2019 (ISA), NDSS 2021 (shadow attacks), S&P 2021 (EAA/SSA).
- **False-alarm risk:** Legitimate post-signing updates are common: LTV/DSS additions (`/DSS`, `/VRI`, document timestamps), later signers' signature fields, and form fill-ins allowed by DocMDP P2.
  - Whitelist those object classes to an "expected" bucket.
  - Only page Contents, Resources/XObject/Font replacement, or new visible annotations should escalate.
  - Even then, a single signer re-saving is REVIEW unless content-bearing objects changed.
- **Test:**
  - Make a PDF, sign it with a self-signed test cert (pyHanko, test-only), then append an incremental update with pikepdf (`save(..., incremental=True)` [U, check API]) that (a) adds a DSS entry, which should be expected, (b) adds a FreeText annotation, which should be REVIEW/Anomalous, or (c) replaces a page /Contents, which should be Anomalous.
  - The authors' PDF-Attacker tool can generate shadow variants, if it is acceptable to use offline.
- **Effort:** 3-5 days.

**P2. DocMDP / certification permission enforcement.**
- **What it does:**
  - Read `/Perms /DocMDP` and the signature reference's `/TransformParams /P` (1 = no changes, 2 = form fill and signing, 3 = additionally annotations).
  - Check the P1 change list against P: any change under P=1, or any annotation added under P=2.
  - Also flag new Widget annotations whose appearance stream is not empty and covers page content. That is the Sneaky Signature pattern: a signature-field appearance overlaying text.
  - Flag annotations with visible appearance or FreeText/Stamp subtypes added after certification. That is the Evil Annotation pattern, which is spec-permitted under P3 but content-altering.
- **Paper basis:** Rohlmann et al. S&P 2021.
- **False-alarm risk:** Moderate under P3, where comments are permitted. Report them as "permitted but visually alters page: REVIEW".
- **Test:** Synthetic certified PDF (pyHanko certify with test keys), then add a FreeText annotation and then a signature widget with an image appearance.
- **Effort:** 2-3 days on top of P1.

**P3. Shadow-attack "hidden pre-sign content" heuristics.**
- **What it does:** Within the *signed* revision, look for content that is present but not displayed and that a later revision makes displayed:
  - Hide variant: an overlay object (full-page image or form XObject) in the signed revision whose reference is removed or replaced afterwards.
  - Replace variant: font or XObject dictionaries redefined after signing.
  - Hide-and-replace variant: the whole page tree or Catalog object redefined after signing, with unreferenced (orphan) objects present in the signed revision.
- **Static signals that are deterministic:**
  - Orphaned objects in the signed revision (defined but unreachable from /Root)
  - Objects redefined after signing whose *previous* version was reachable from a page
  - Catalog (/Root) redefined after signing
  - Pages with an overlay image or form XObject covering more than 90% of the MediaBox
- **Paper basis:** NDSS 2021.
- **False-alarm risk:** Orphaned objects are common in files from many producers (unused fonts, edit leftovers). Use them only as a supporting signal combined with a post-signature redefinition.
- **Effort:** 3-4 days.

**P4. Xref and trailer structural integrity (ISA-style malformation).**
- **What it does:** For each revision, check:
  - `startxref` points to a real xref table or stream
  - `/Prev` chain is consistent
  - every xref entry offset lands on an `N G obj` header
  - every `obj` has a matching `endobj`
  - no objects exist in a revision that its xref does not list (the attacker trick)
  - trailer `/Size` is consistent
  - no bytes after the final `%%EOF` except whitespace

  Compare a lenient parse with a strict, reconstructed parse; if they disagree, report it.
- **Paper basis:** CCS 2019 (ISA, and SWA, which relocates signed bytes and pads the ByteRange gap).
- **Extend the existing /ByteRange check:**
  - The ByteRange must start at 0.
  - The gap must contain exactly one `<hex>` /Contents value and nothing else.
  - The signature dictionary must lie inside the covered range.
  - There must be exactly one ByteRange per signature, without overlaps.
- **False-alarm risk:** Low to moderate. Many real-world PDFs have minor xref offset errors that viewers repair. Report repairable offsets as REVIEW, and reserve Anomalous for a revision that contains undeclared objects after a signature.
- **Test:** Hand-craft malformed incremental sections in Python (byte-level).
- **Effort:** 2-3 days.

**P5. Revision recovery and rendering diff (explainability aid).**
- **What it does:** Write each revision's truncated bytes out as a standalone PDF, then extract per-page text with pypdf for each revision and diff it. Optional rasterisation is excluded unless a renderer is permitted (pdfium or mupdf are not pure-Python; Poppler would be an external dependency).
- **Output example:** "Page 1 text in signed revision: 'Amount: 100'. In final revision: 'Amount: 1,000,000'."
- **Paper basis:** The Register summary of S&P 2021 ("can be discovered later when the PDF files are compared").
- **False-alarm risk:** Text extraction is order-sensitive, so diff on normalised token multisets.
- **Effort:** 1-2 days.

**P6. Producer / serialisation consistency.**
- **What it does:**
  - Compare the `/Producer` and `/Creator` of each revision (the DocInfo dictionary often changes per revision) and the XMP `xmpMM:History` against observable serialisation traits per revision: xref table vs xref stream, object streams, line endings, ID array change, linearization dictionary present but invalidated by later updates.
  - Flag, for example, "revision 3 serialised in a style unlike its declared Producer".
- **Paper basis:** Adhatarao & Lauradoux 2022 [U] coding-style forensics. It extends the existing DocInfo-vs-XMP check.
- **False-alarm risk:** Moderate. This needs a style reference table and should be REVIEW only.
- **Effort:** 3+ days, plus reference collection.

### Gaps
- The NDSS 2021 paper's exact PDF-Detector rules and the S&P 2021 countermeasure list could not be fetched (tool limit hit during the fetch). The upgrade rules above are derived from the abstracts and attack descriptions, not the papers' own rule text, so they should be checked against the PDFs linked above.
- No peer-reviewed PDF metadata/producer forensic paper was verified this session. The Adhatarao & Lauradoux reference is unverified.
- No published false-positive rates were found for "objects changed after signature" on real-world corpora, such as LTV-enabled government PDFs.

## Evaluation datasets and standards

### Takeaway
Very little was verified here. For a deterministic tool, the most practical evaluation is synthetic generation (Pillow and pikepdf/pyHanko with test keys) plus the authors' own attack corpora (pdf-insecurity.org) and the social-network image sets from UNICT.

### Cited Findings
- The pdf-insecurity.org site hosts the CCS 2019 paper, and the NDSS 2021 authors released PDF-Attacker for generating shadow-attack test files. — [pdf-insecurity.org paper](https://pdf-insecurity.org/download/paper-pdf-signatures-ccs2019.pdf); [NDSS page](https://ndss-symposium.org/ndss-paper/shadow-attacks-hiding-and-replacing-content-in-signed-pdfs)
- UNICT IPLab hosts the social-network image ballistics resources for Giudice et al. — [IPLab](https://iplab.dmi.unict.it/DigitalForensics/social_image_forensics)
- Kee et al. 2011 used a database of more than 1.3 million images across 773 camera and phone models. It is a methodology reference for building a header-signature reference table, not a released dataset (release status unverified). — [PDF](https://farid.berkeley.edu/downloads/publications/tifs11a.pdf)

### Inferences
- Build the regression suite in three tiers:
  1. Synthetic files, which are deterministic and generated in CI.
  2. Attack corpora (PDF-Attacker output, CCS 2019 demo files).
  3. A small set of real-device and real-app samples collected by the project. For these, record the OS or app version, because fingerprints drift.
- The NIST MFC (Media Forensics Challenge) datasets [U] are ML-oriented. They are optional for spot-checking J3/J4 against manipulated images and are not a primary benchmark.

### Gaps
- VISION dataset, NIST MFC, RAISE, FODB and Dresden licences and availability were not verified this session.
