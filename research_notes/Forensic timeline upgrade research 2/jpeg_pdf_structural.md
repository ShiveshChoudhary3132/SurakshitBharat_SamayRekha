# Structural (non-ML) forensic checks for JPEG and PDF beyond the current tool

Scope: offline, deterministic, CPU-only checks built with Pillow, numpy, pikepdf and pypdf, each roughly a day of work. The tool already covers the quantisation-table quality estimate, segment markers, EXIF dates and dimensions, a messaging-app re-encode fingerprint, the EXIF thumbnail vs the main image, incremental-update count, /ByteRange coverage, DocInfo vs XMP, a text diff of the signed revision, classification of post-signing objects, and DocMDP P-levels. Checks below are additions to that.

Marking convention: **[verified]** means I read the claim in the primary text during this session. **[unverified]** means it comes from background knowledge or a secondary summary and was not confirmed against the primary source.

## Q1. JPEG header / "software signature" databases (Kee, Johnson & Farid 2011; Kornblum 2008) and building a local table

### Takeaway
Kee, Johnson & Farid build a 576-value exact-match signature: image dimensions, quantisation tables, Huffman code-length counts, the same three items again for the thumbnail, and eight EXIF IFD entry counts. They compare it against known-authentic signatures for the make and model named in EXIF. A mismatch is "strong evidence" of tampering, and Photoshop's tables collided with none of 9,163 camera configurations. An offline tool can do the same with a self-built table: harvest signatures from images of known provenance (the user's own cameras, libjpeg/Pillow/Photoshop/GIMP/messaging-app re-saves), and report "matches software X" or "no match for the claimed camera". A miss should be phrased as "unknown", never as "fake".

### Cited Findings
- **Paper:** E. Kee, M. K. Johnson, H. Farid, "Digital Image Authentication From JPEG Headers", IEEE TIFS 6(3):1066–1075, 2011, DOI 10.1109/TIFS.2011.2128309 [verified] — [PDF (hfarid.org)](https://hfarid.org/downloads/publications/tifs11a.pdf); [MIT copy](https://people.csail.mit.edu/kimo/publications/jpeg/tifs11a.pdf)
- **Main-image part (284 values):** 2 dimensions stored as (min, max) so orientation doesn't matter, 192 quantisation values, and 90 Huffman values. The quantisation values are three 8×8 tables (Y, Cb, Cr), each in column order. The Huffman values are 6 tables (DC and AC for Y/Cb/Cr) × 15 counts of codes of length 1..15. They store the BITS length-count vector, not the actual codes [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **Chroma tables:** In every camera they analysed, Cb and Cr used the same parameters [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **Thumbnail part (284 values):** Same layout as the main image. If there is no thumbnail, or it isn't JPEG-encoded, all 284 values are set to 0, and the absence itself counts as a camera feature [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **EXIF part (8 values):** The number of entries in each of the 5 standard IFDs (Primary, Exif, Interop, Thumbnail, GPS). On top of that: the count of extra IFDs, the total entries in those extra IFDs, and the count of EXIF parser errors. Editing a field's value does not change the counts. Adding or deleting fields does [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **Matching:** Signatures are compared for exact identity. Images that share a signature form an "equivalence class". The signature is checked against authentic signatures for the same make and model, and a mismatch is described as "strong evidence of some form of tampering" [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **Database build:**
  - Started from about 10M Flickr images tagged "original".
  - Dropped images whose EXIF Software field named any of a list of editors (Photoshop, GIMP, Picasa, Paint.NET, Lightroom-type tools and others).
  - Dropped images at Flickr resize dimensions (640–2048) that used Flickr's two re-encode tables.
  - Kept only (make, model, signature) triples seen in at least 25 images.
  - Result: about 1.3M images, 9,163 configurations, 773 models, 33 makes, about 12 signatures per model (each resolution/quality setting gives a new one) [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **Distinctiveness (share of configurations in an equivalence class of size 1):**
  - Full 576-value signature: 69.1%; largest class 14.
  - Main image only: 12.9%; largest class 185.
  - Thumbnail only: 1.1%; largest class 960.
  - EXIF counts only: 8.8%.
  - Main image + thumbnail: 24.9%.
  - Per image: 62.4% are unique and 80.4% fall in a class of size ≤3.
  - Collisions are almost always within the same manufacturer and series (Sony DSC, Canon PowerShot, RIM BlackBerry) [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **Most and least discriminating parts:** EXIF counts were the most discriminating, then image dimensions, then the Y quantisation table. Huffman tables and thumbnail dimensions were the least discriminating [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **Photoshop:** Versions 3, 4, 7 and CS–CS5 at every quality were compared on quantisation and Huffman values only. None overlapped any of the 9,163 camera configurations [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **Known limits (stated by the authors):**
  - A forger can re-save with the camera's exact parameters and EXIF layout.
  - A print-and-rephotograph attack defeats it.
  - RAW→JPEG conversions are hard to tell apart from in-camera JPEGs.
  - The database needs constant updating as new phones ship [verified] — [Kee et al. 2011](https://hfarid.org/downloads/publications/tifs11a.pdf)
- **Kornblum 2008:** J. Kornblum, "Using JPEG quantization tables to identify imagery processed by software", DFRWS USA 2008 (Digital Investigation 5 supplement). It argues quantisation tables can separate software-processed from unprocessed images, to "identify and eliminate" likely altered images, and warns that false positives are possible [abstract verified; full text not read; DOI 10.1016/j.diin.2008.05.004 from an aggregator, unverified] — [DFRWS page](https://dfrws.org/presentation/using-jpeg-quantization-tables-to-identify-imagery-processed-by-software/)
- **Kornblum's "Calvin" tool:** Kornblum reportedly described a classifier ("Calvin") that sorts quantisation tables into standard IJG-scaled tables (typical of software), "extended" tables, and custom or camera tables [unverified; not confirmed in sources fetched] — [DFRWS page](https://dfrws.org/presentation/using-jpeg-quantization-tables-to-identify-imagery-processed-by-software/)

### Inferences
- **What to implement (about 1 day):**
  - Parse DQT, DHT (BITS arrays) and SOF from both the main image and the IFD1 thumbnail. The thumbnail is a JPEG blob at JPEGInterchangeFormat/Length, so plain byte parsing works and ExifTool isn't needed.
  - Count entries per IFD with Pillow's `getexif()` / `get_ifd()`. Pillow does not report parser errors, so drop that one feature or count raw-TIFF parse anomalies yourself.
  - Hash the canonical vector with SHA-256 and look it up in a local JSON table: hash → {source, make/model, software, notes}.
- **Building the table without proprietary data:**
  1. Generate software entries by re-saving a test image through each local encoder at every quality: Pillow/libjpeg-turbo at q=1..100 with each subsampling, plus mozjpeg, GIMP and ImageMagick if installed.
  2. Tag the IJG standard tables (Annex K scaled by quality) as "standard IJG scaling". The tool already estimates quality, so add an "exact IJG table yes/no" flag.
  3. Add a manual-contribution mode: a user supplies originals from their own phone or camera, and the tool records (make, model, signature) once N≥3 consistent images agree. This mirrors Kee's ≥25 rule, at a smaller scale.
  4. Ship known messaging-app tables (already fingerprinted by the tool) in the same table.
- **Pre-filter:** An exact IJG-scaled table under a camera Make/Model is a cheap, strong flag in the Kornblum spirit. Many phone ISPs use custom or adaptive tables, but some vendors do use IJG tables, so treat it as "consistent with software re-save" rather than proof.
- **Pitfalls (legitimate triggers):**
  - Phones with adaptive or per-scene quantisation (many modern smartphones) produce many signatures per model, so an exact-match table will often miss. Report "unknown", not "mismatch".
  - Firmware updates change tables.
  - HEIC→JPEG export on the phone or OS gives software-like tables.
  - Cloud backups (Google Photos, iCloud export) and social-media downloads re-encode.
  - RAW workflows (Lightroom, darktable) are legitimate editing.
  - EXIF-count changes come from benign tools that add GPS or rating tags (Windows Explorer, photo managers).

### Gaps
- Kornblum's full text (the exact Calvin categories and false-positive figures) wasn't retrieved, so those details are unverified.
- No public, licence-clean camera-signature database was found. Kee's database was not released as far as I found.
- The Kee & Farid SPIE 2010 thumbnail paper wasn't read.

## Q2. Double JPEG compression from DCT histograms (periodic artefacts, Benford, aligned vs non-aligned): which fit one numpy pass, and what are the false-alarm rates?

### Takeaway
The cheapest robust signal is the periodicity or "comb" of each low-frequency AC coefficient's histogram after quantisation (Popescu & Farid; Lukáš & Fridrich). It shows up clearly when QF1 < QF2 on an aligned grid, and is weak or absent when QF2 ≤ QF1 or the grid is shifted. Mahdian & Saic found the raw Popescu–Farid FFT test gives "a big number of false-positives" on natural and especially scanned images. Their fix was to trim histogram margins and use AC terms only, with SVMs tuned to a 1% false-positive rate. The first-digit (Benford) test is a one-pass numpy feature, but the paper uses it with a classifier, so its false-alarm rate depends on thresholds. Report the output as a graded "re-compression likely" indicator, not a verdict.

### Cited Findings
- **Popescu & Farid:** Their method takes the Fourier transform of each DCT coefficient's histogram and looks for the periodic artefacts that two quantisations leave behind. The peak positions also allow estimating the primary quality. Mahdian & Saic cite Popescu's 2005 Dartmouth PhD thesis for this; the commonly cited conference version is Popescu & Farid, "Statistical tools for digital forensics", Information Hiding 2004 [method verified via Mahdian; IH 2004 venue unverified] — [Mahdian & Saic](https://library.utia.cas.cz/separaty/2011/ZOI/mahdian-detecting%20double%20compressed%20jpeg%20images.pdf)
- **Lukáš & Fridrich:** "Estimation of primary quantization matrix in double compressed JPEG images", DFRWS 2003. It compares three approaches: two histogram-matching methods and a neural-network classifier, the last being the most effective [verified via citation] — [Mahdian & Saic](https://library.utia.cas.cz/separaty/2011/ZOI/mahdian-detecting%20double%20compressed%20jpeg%20images.pdf)
- **False alarms of the raw FFT test:**
  - Natural images with "non-perfect histograms" (not well-decaying Laplacian or Gaussian shapes) produce false positives.
  - False positives rise "rapidly" on unnatural images such as scanned paper forms.
  - On the authors' test set the Popescu–Farid method gave "a big number of false-positives" and missed many double-compressed images [verified] — [Mahdian & Saic](https://library.utia.cas.cz/separaty/2011/ZOI/mahdian-detecting%20double%20compressed%20jpeg%20images.pdf)
- **Deterministic fixes:** Trim the margins of each histogram before the FFT, because images with few colours behave oddly in the tails. Use only AC coefficients; this "significantly improves" the output [verified] — [Mahdian & Saic](https://library.utia.cas.cz/separaty/2011/ZOI/mahdian-detecting%20double%20compressed%20jpeg%20images.pdf)
- **Mahdian & Saic setup:** They use soft-margin Gaussian SVMs with the false-positive rate fixed at 1%, trained for quantisation steps 1..25, and tested on 1,000 images compressed at Q1 and then Q2. Their exact venue isn't in the text I extracted; it is reportedly ICDP 2009 [venue unverified] — [Mahdian & Saic](https://library.utia.cas.cz/separaty/2011/ZOI/mahdian-detecting%20double%20compressed%20jpeg%20images.pdf)
- **Fu, Shi & Su:** "A generalized Benford's law for JPEG coefficients and its applications in image forensics", Proc. SPIE 6505, 2007. Its parametric first-digit model of quantised JPEG coefficients holds for single compression and is violated after double compression. It is also used to detect earlier JPEG compression in bitmaps and to estimate the quality factor [verified via abstract / NJIT record] — [NJIT](https://digitalcommons.njit.edu/fac_pubs/13691); [SPIE](https://remotesensing.spiedigitallibrary.org/conference-proceedings-of-spie/6505/65051L/A-generalized-Benfords-law-for-JPEG-coefficients-and-its-applications/10.1117/12.704723.full)
- **Benford follow-up:** A later APSIPA Transactions paper extends first-digit features to detecting multiple compressions [verified via snippet] — [Cambridge](https://www.cambridge.org/core/product/D9862DD7219DDEDA6063635045490295)
- **Bianchi & Piva:** "Image forgery localization via block-grained analysis of JPEG artifacts", IEEE TIFS 7(3):1003–1017, 2012, DOI 10.1109/TIFS.2012.2187516. It gives a unified statistical model of DCT coefficients for both aligned (A-DJPG, same 8×8 grid) and non-aligned (NA-DJPG, shifted grid) double compression, and outputs a per-block likelihood map without manual selection of a suspect region [verified via repository record and Barni et al. summary] — [IRIS PoliTo](https://iris.polito.it/handle/11583/2505892); [Barni et al. 2017 arXiv](https://arxiv.org/pdf/1708.00930)
- **Aligned-only methods:** These fail to detect non-aligned double compression [verified, Barni et al.] — [arXiv 1708.00930](https://arxiv.org/pdf/1708.00930)
- **Bianchi & Piva figures:** Their accuracy numbers and QF-pair tables were not retrieved; the OA PDF returned HTTP 403.

### Inferences
- **One numpy pass (about 1 day).** Decode the quantised DCT coefficients directly. Pillow does not expose them; either use a small pure-Python Huffman decoder for baseline JPEG, or approximate by decoding to pixels, re-taking the 8×8 DCT on the known grid and dividing by the stored Q.
  - **(a) Comb test:** For roughly the first 9–15 zig-zag AC positions, build histograms of the dequantised values in units of Q2. Trim the tails (Mahdian), take the FFT of the zero-mean histogram, and score the off-DC peak energy. Calibrate the threshold on locally generated single-compressed images (Pillow at QF 50–100) to a target such as 1% false positives, following Mahdian's 1% working point.
  - **(b) Benford test:** Compute the first-digit distribution of non-zero AC coefficients and a chi-square or divergence against the Fu–Shi–Su fitted curve. The fit parameters depend on Q, so calibrate locally.
  - **(c) Grid-shift check (cheap NA-DJPG proxy):** Measure blockiness for each of the 64 (dx, dy) offsets on the decoded pixels. A peak away from (0, 0) means a previous JPEG grid that has been cropped or shifted. This is a strong, simple sign of crop-then-resave or pasted content. The Bianchi & Piva NA model is the principled version; the blockiness proxy is my inference.
- **Robustness ranking:** (c) grid offset and (a) the comb at QF1 < QF2 are the most deterministic. Benford is the weakest alone. Full Bianchi–Piva localisation is likely more than a day (EM over Q1 and the shift).
- **Pitfalls (legitimate triggers):**
  - Nearly every image that has been shared has been double-compressed by messaging apps, social platforms or cloud export, so "double compressed" alone says little. Combine it with the existing messaging-app fingerprint.
  - Scans, screenshots, text and low-colour images cause false positives (Mahdian).
  - Re-saving at the same QF leaves almost no trace.
  - Resizing destroys the artefact.
  - Rotation without lossless transform re-encodes the image.
  - Some phone pipelines re-encode internally (HDR or "edit" saves).

### Gaps
- No verified per-QF false-alarm rates for the Popescu–Farid, Fu–Shi–Su or Bianchi–Piva detectors; Mahdian's Table 1 numbers didn't extract cleanly.
- The Popescu & Farid IH 2004 and Lukáš & Fridrich DFRWS 2003 primary texts were not read directly.

## Q3. PDF: shadow attacks (Mainka, Mladenov, Rohlmann, NDSS 2021) and other structural signatures (xref and offsets, object streams, /ID, producer fingerprints)

### Takeaway
Shadow attacks plant hidden content before signing and then reveal it with a post-signing incremental update that viewers treat as harmless. The update might only change the xref, re-declare the same objects in a new order, replace a form field's /BBox appearance while /V stays the same, add a font that overwrites an existing one, or flip free/in-use flags. The structural signatures are specific and cheap to check with pikepdf or pypdf, by parsing each revision separately and diffing object maps. The PDF-forensics literature on producer and /ID fingerprints is thin and mostly practitioner material; I found no peer-reviewed "Adler" PDF-forensics paper.

### Cited Findings
- **Paper:** C. Mainka, V. Mladenov, S. Rohlmann, "Shadow Attacks: Hiding and Replacing Content in Signed PDFs", NDSS 2021. 16 of 29 viewers (including Adobe Acrobat and Foxit) were vulnerable to at least one attack, and the authors released PDF-Attacker and PDF-Detector [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Harmless-change classes the attacks abuse** [all verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf):
  - appending a new xref and trailer;
  - overwriting objects considered harmless (fonts, metadata), as opposed to the Catalog/Pages/Page/Contents objects that the earlier ISA fixes guard;
  - overlapping objects, where declaration order decides which one is on top;
  - changing a form field's overlay or appearance.
- **Hide V1 (hide via referenced object):**
  - Before signing, an overlay image or form field covers the shadow content.
  - After signing, the overlay is hidden. The simple approach of setting its xref entry to free is flagged by Adobe. Instead, the attacker re-uses the same object ID with a different type (an Image becomes XML /Metadata) in the update.
  - Signature: same object number redefined with a changed /Type or /Subtype in a post-signature revision [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Hide V2 (hide via object order):**
  - Two form fields of the same size at the same x-y position: only the last declared is shown.
  - The update re-declares the original and shadow fields, unchanged, in swapped order.
  - Signature: post-signing re-declaration of unchanged objects whose bytes are identical but whose order or offset differs [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Replace V1 (replace via overlay):**
  - Pre-filled text fields are signed.
  - Afterwards the overlay in /BBox (the appearance) is replaced while /V stays the same, and viewers treat that as harmless.
  - Signature: the widget's /AP or /BBox stream changed post-signing while /V is unchanged, so the appearance no longer matches the value [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Replace V2 (replace via overwrite, fonts):**
  - A new font description overwrites the earlier one so that glyphs render different digits. The paper's example turns an IBAN "US90 5628…" into "US01 2345…".
  - Detection is to "scan updates after signing for added FontFile objects" and compare their object numbers with existing FontFiles [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Hide-and-Replace V1 (change object references):**
  - The signed file holds two bodies with the same object ID; the xref points at the benign one.
  - After signing, a new xref points that ID, or the Catalog, at the shadow body.
  - Signature: an object number with more than one `N G obj` definition inside the signed byte range, or objects in the signed region that the signed revision's xref does not reference [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Hide-and-Replace V2 (change object usage):**
  - Post-signing xref entries flip objects between free ("f") and in use ("n") without touching the objects themselves [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Which variants a careful signer could spot:**
  - Hide-and-Replace is "entirely concealed" from signers.
  - Hide V1 might be caught by text search or select-all.
  - Replace V1 shows only if the field is editable and the user clicks into it, and the attacker controls editability.
  - The font variant leaks through copy-paste, which yields the original value [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **PDF-Detector, prevention mode (before signing):**
  - Computes bounding-box collisions between images, text and fields, as a percentage overlap, because slight overlaps are normal.
  - For Hide-and-Replace, it rebuilds the Pages/Kids references and compares them with the source to find content reachable only by shadow paths.
  - Replace cannot be prevented, since adding fonts is benign [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **PDF-Detector, detection mode (after signing):**
  - Truncates to the first signature's revision, compares it with the current document, and looks for objects that are missing or redirected.
  - Uses PDFMiner and pdfrw, decompressing with pdftk.
  - Tuned on only 26 files from PDF-Attacker, so no false-positive rate on real-world PDFs is reported [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Vendor fixes:**
  - Adobe and PDF Architect compare the parsed document with and without each post-signature update.
  - PDF Architect marks a signature invalid if an update overwrites a font.
  - LibreOffice now flags any post-signature incremental update that changes content [verified] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Earlier ISA attacks:** The incremental saving attacks of Mladenov et al. 2019 used malformed updates, in four categories: forbidden objects, invalid objects, missing xref and missing trailer. Shadow attacks need no malformation [verified]. That paper is "1 Trillion Dollar Refund: How to Spoof PDF Signatures", ACM CCS 2019, which also introduced USF and SWA [title and venue unverified, from background knowledge] — [NDSS PDF](https://www.ndss-symposium.org/wp-content/uploads/ndss2021_1B-4_24117_paper.pdf)
- **Certification attacks:** Rohlmann, Mladenov, Mainka, Schwenk, "Breaking the Specification: PDF Certification", IEEE S&P 2021, pp. 1485–1501. Evil Annotation Attack (EAA): changed visible content in 15 of 26 viewers. Sneaky Signature Attack (SSA): 8 of 26. Only 2 viewers were secure against all attacks [verified via abstract]. The press release instead says 24 of 26 were breakable by at least one attack, a framing that differs from the abstract — [RUB](https://casa.rub.de/forschung/publikationen/detail/breaking-the-specification-pdf-certification); [EurekAlert](https://www.eurekalert.org/news-releases/805735)
- **EAA and SSA mechanics:** EAA adds annotations such as FreeText, Stamp or Redact with an /AP that draws over content, under a P2 or P3 certification. SSA adds a signature field whose appearance overlays content, which P2 allows [unverified, background knowledge] — [pdf-insecurity / RUB](https://nds.ruhr-uni-bochum.de/research/publications/breaking-specification-pdf-certification/index.html)
- **Residual information:** Chung, Park, Lee, "Forensic Analysis of Residual Information in Adobe PDF Files", arXiv 2003.10546 (2020). Data from before modifications can remain in PDFs and reveal how the file was written, and some PDF attributes can hide data. It also notes that revision history is recoverable after "Save" (an incremental update) but not after "Save As" [verified via abstract and search snippet] — [arXiv](https://arxiv.org/abs/2003.10546)
- **Grobler, Makura, Venter 2025:** "A Technique for the Detection of PDF Tampering or Forgery", SAICSIT 2024 online proceedings / arXiv 2507.00827. It uses page objects to detect text, image and metadata changes; the features and evaluation weren't visible in the abstract [verified abstract only] — [arXiv](https://arxiv.org/abs/2507.00827)
- **Practitioner material (not peer-reviewed):**
  - Walk /Prev from the last startxref to recover each revision.
  - An original trailer with identical /ID halves followed by a later trailer with a changed second half points to a later save.
  - Producer is supposed to be updated by each processor while Creator stays stable, but a naive "Producer ≠ Creator means suspicious" rule gives a false-positive rate that makes it "useless in practice", and some tools don't update Producer [unverified practitioner claims] — [DEV: xref forensics](https://dev.to/iurii_rogulia/pdf-xref-table-forensics-detect-edits-from-file-structure-3n7i); [DEV: editing tools](https://dev.to/iurii_rogulia/common-pdf-editing-tools-and-how-we-detect-their-traces-7j0)
- **Defence of incremental saves:** A PDF Association talk ("In Defence of Incremental Saves", Cherie Ekholm, 2025) argues incremental saves are a legitimate, expected workflow [title only seen in search results] — [pdfa.org](https://pdfa.org/wp-content/uploads/2025/10/1-3-11_00-CherieEkholm-In_Defence_of_Incremental_Saves.pdf)
- **No "Adler" paper found:** I found no peer-reviewed "Adler et al." PDF-forensics paper on producer or /ID fingerprints. Treat that attribution as unverified.

### Inferences
Concrete checks, each about a day, that complement the existing tool.

1. **Duplicate object definitions inside the signed range** (Hide-and-Replace V1). Regex-scan the raw bytes within /ByteRange for `(\d+)\s+(\d+)\s+obj`. Flag any (num, gen) defined twice in one revision, and any object body inside the signed range that the signed revision's xref doesn't reference (orphans). Orphans are also the prevention-time signature of Hide V1, Hide-and-Replace and Replace V2, where hidden content is present before signing.
2. **Per-revision object map diff.** For each revision, truncate at each `%%EOF` and open with pikepdf, or parse the xref by hand. Build {objnum: (type/subtype, stream hash, offset, in-use flag)}. Then, after signing, flag:
   - (a) type or subtype changes for the same object number (Hide V1);
   - (b) n→f or f→n flips (Hide-and-Replace V2);
   - (c) redefinitions with identical bytes but a new offset or declaration order (Hide V2);
   - (d) a changed /Root, /Pages or /Kids target;
   - (e) new or changed /FontFile, /FontFile2 or /FontFile3 objects, or a font dict whose /FontDescriptor changed (Replace V2);
   - (f) a widget whose /AP or /BBox stream hash changed while /V is unchanged (Replace V1);
   - (g) new /Annots entries with an /AP that overlaps page text, and new signature-field widgets with non-empty appearances (EAA/SSA, cross-checked against the P-level the tool already reads).
3. **Overlay or collision check on the signed revision.** For each page, collect image XObject placements (the CTM from the content stream via pikepdf's `parse_content_stream`), widget and annotation /Rect values, and text extents. Report the percentage overlap of opaque images or widgets over text, as PDF-Detector does, and ignore small overlaps.
4. **Xref and offset consistency.** For each classic xref subsection, check that every 'n' offset lands exactly on `N G obj`. The gen in the xref should match the object header. Check that startxref points at `xref` or at an XRef stream. The /Prev chain must be acyclic and strictly decreasing, and /Size must be monotonic. Flag hybrid files (/XRefStm) and object numbers above /Size. pikepdf (qpdf) silently repairs bad files, so record `pdf.is_repaired` or qpdf warnings as a signal.
5. **Object stream oddities.** Flag:
   - objects present both in an /ObjStm and as a top-level object;
   - an /ObjStm whose /N doesn't match its header count;
   - ObjStms added after signing that redefine signed object numbers;
   - xref-stream /W field widths unusual for the claimed Producer.
6. **/ID across revisions.** ISO 32000 says ID[0] is fixed at creation and ID[1] changes on modification [background knowledge, unverified here]. Check that ID[0] is identical in every trailer, and that ID[1] changes when content changes. An ID[0] change suggests a full rewrite or "Save As" by another tool. A missing /ID in a later revision, when the earlier one had it, suggests a hand-crafted update.
7. **Editor fingerprint from revision structure.** Record a per-revision tuple: xref form (table or stream), use of object streams, whether the update re-writes the Catalog, the header comment bytes, line endings, `%%EOF` spacing, /ID format, and the XMP toolkit string. Build a local lookup by saving test files through locally available tools (qpdf, pikepdf, pypdf, LibreOffice, Ghostscript). Same method as the JPEG table in Q1. This is the same principle as Kee et al. applied to PDFs; I found no published validation.

**Pitfalls (legitimate workflows that trigger these checks):**
- Multiple signers, timestamping (DocTimeStamp) and LTV/DSS additions all add revisions with new objects, and DSS adds a /DSS dictionary and changes the Catalog.
- Form filling within the allowed P-level changes /V and regenerates /AP.
- Viewers regenerate appearances on open-and-save (NeedAppearances).
- Acrobat "Save" after commenting adds annotations, which is legitimate under P3 or uncertified signatures.
- Linearised files have two xref sections by design.
- Some producers write duplicate object definitions or orphan objects through plain sloppiness: scanners, older libraries, and PDFs concatenated by naive tools.
- Optimisers and "Save As" rewrite the whole file and reset revisions and /ID.
- Font subsetting by editors legitimately adds FontFile objects in updates.
- Overlapping images and text are normal for letterheads, watermarks and scanned PDFs with an OCR text layer (the image covers the text by design), so the collision check needs a scanned-page/OCR exemption.

### Gaps
- No verified false-positive rate exists for any shadow-attack detector on real-world corpora; PDF-Detector was tuned on 26 synthetic files.
- No peer-reviewed producer or /ID fingerprint study was found; the "Adler" reference is unconfirmed.
- The Chung et al. full text (which residual structures are producer-specific) wasn't read.
- The exact ISO 32000 wording on /ID semantics wasn't re-verified this session.
- The EAA/SSA mechanism details come from memory and were not checked against the S&P paper text.
