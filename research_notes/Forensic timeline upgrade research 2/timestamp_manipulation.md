# Detecting Timestamp Manipulation and Backdating in Digital Evidence (file listings, EXIF, chat exports, call/SMS logs, DVR logs)

Scope note: These notes cover offline, deterministic rules. Each rule lists its inputs, the exact test, the false-alarm risks and citations. Source quality is marked. "[UNVERIFIED]" means I could not open a full text or primary source in this session, so the claim rests on abstracts, citing papers or my own background knowledge. The tool already has three rules: reply placed before its message, deleted call (a gap against the CDR) and photo mtime vs EXIF. These notes do not repeat them.

Core bibliography (verified to exist, with venue):
- Chow, Kwan, Law, Lai (2007). "The Rules of Time on NTFS File System." SADFE'07, IEEE, pp. 71-85. Cited in [Bouma et al. 2023](https://cs.ou.nl/members/hugo/papers/ares23.pdf).
- Bang, Yoo, Lee (2009). "Analysis of time information for digital investigation" (FAT and NTFS). [Korea Univ.](https://pure.korea.ac.kr/en/publications/analysis-of-time-information-for-digital-investigation/)
- Bang, Yoo, Lee (2011). "Analysis of changes in file time attributes with file manipulation." Digital Investigation 7(3-4):135-144, doi:10.1016/j.diin.2010.12.001. [Korea Univ. repository](https://scholar.korea.ac.kr/handle/2021.sw.korea/112698)
- Ding & Zou (2011). "Time based data forensic and cross-reference analysis." ACM SAC 2011, Computer Forensics track, pp. 185-190. Citation taken from [Bouma et al. 2023](https://cs.ou.nl/members/hugo/papers/ares23.pdf). I did not read the original.
- Willassen (2008). "Hypothesis-Based Investigation of Digital Timestamps." Advances in Digital Forensics IV (IFIP WG 11.9, vol. 285), Springer, pp. 75-86. [Springer](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7). Related papers: IJDCF 2009 "A Model Based Approach to Timestamp Evidence Interpretation" and e-Forensics 2008 "Timestamp evidence correlation by model based clock hypothesis testing" ([EUDL](https://eudl.eu/doi/10.4108/e-forensics.2008.2637)).
- Schatz, Mohay, Clark (2006). "A correlation method for establishing provenance of timestamps in digital evidence." Digital Investigation 3(S):98-107. Cited in [Bouma et al. 2023](https://cs.ou.nl/members/hugo/papers/ares23.pdf).
- Cho (2013). $LogFile as a source for timestamp validation; also Cho (2016), "Data Hiding in NTFS Timestamps for Anti-Forensics," IJIBC 8(3). Cited in [Bouma et al. 2023](https://cs.ou.nl/members/hugo/papers/ares23.pdf).
- Minnaard et al. (2014). "Timestomping NTFS." MSc research project, University of Amsterdam. Cited in [ERCIM News 129](https://ercim-news.ercim.eu/en129/special/timestamp-patterns-in-windows-forensics).
- Palmbach & Breitinger (2020). "Artifacts for detecting timestamp manipulation in NTFS on Windows and their reliability." FSI: Digital Investigation 32, 300920 (DFRWS EU 2020). [Augsburg OPUS](https://opus.bibliothek.uni-augsburg.de/opus4/frontdoor/index/index/docId/117569)
- Galhuber & Luh (2021). "Time for Truth: Forensic Analysis of NTFS Timestamps." ARES 2021 (WSDF), ACM, doi:10.1145/3465481.3470016. [Univie eprints](https://eprints.cs.univie.ac.at/7091)
- Nordvik & Axelsson (2022). "It is about time: Do exFAT implementations handle timestamps correctly?" FSI: Digital Investigation 42, 301476. [NTNU Open](https://ntnuopen.ntnu.no/ntnu-xmlui/handle/11250/3057343?show=full)
- Bouma, Jonker, van der Meer, van den Aker (2023). "Reconstructing Timelines: From NTFS Timestamps to File Histories." ARES 2023, ACM. [PDF](https://cs.ou.nl/members/hugo/papers/ares23.pdf). I read the full text.
- Dreier, Vanini, Hargreaves, Breitinger, Freiling (2024). "Beyond timestamps: Integrating implicit timing information into digital forensic timelines." FSI: Digital Investigation 49, 301755 (DFRWS USA 2024). [talk page](https://citation.thinkst.com/talk/89934)
- Vanini, Gruber, Hargreaves, Benenson, Freiling, Breitinger (2024/2025). "Strategies and Challenges of Timestamp Tampering for Improved Digital Forensic Event Reconstruction." arXiv:2501.00175; DFRWS EU 2025 Doctoral Symposium. [arXiv](https://arxiv.org/html/2501.00175v1)
- Singh & Gupta (2019). IFIP chapter on ext4 and NTFS timestamp patterns. [Springer PDF](https://link.springer.com/content/pdf/10.1007/978-3-030-28752-8_9.pdf)
- Kee, Johnson, Farid (2011). "Digital Image Authentication From JPEG Headers." IEEE TIFS. [PDF](https://farid.berkeley.edu/downloads/publications/tifs11a.pdf)
- Padilha et al. "Content-Aware Detection of Temporal Metadata Manipulation." IEEE TIFS, arXiv:2103.04736. [arXiv](https://arxiv.org/abs/2103.04736v2). This is content-based and learning-based, so it is out of scope for the tool. It is listed only for context.
- Anglano (2014). "Forensic analysis of WhatsApp Messenger on Android smartphones." Digital Investigation 11(3):201-213, doi:10.1016/j.diin.2014.04.003. [arXiv](https://arxiv.org/abs/1507.07739)

---

## Q1. File-system timestamp-forgery detection ($SI/$FN, nanosecond-zero, sequence anomalies, FS precision). Which rules work from a file listing alone?

### Takeaway
The best-validated NTFS checks ($SI vs $FN, $LogFile/$UsnJrnl, LNK and prefetch cross-checks) need raw MFT or OS artifacts that a handset listing does not contain. Four checks transfer to a path/size/mtime listing:
- sub-second precision fingerprints, where whole-second values are a timestomp tell and the expected resolution depends on the file system;
- a ctime/mtime causality check when ctime is the inode change time;
- name-sequence vs time-order inversions, which applies Dreier et al.'s "implicit timing" idea;
- impossible values (dates before the device, OS or app existed, future dates, mtime later than the extraction time).
Every published detector is defeatable by an informed forger: Palmbach & Breitinger found that no artifact they examined withstood active manipulation. So the output should be "inconsistency found", never "no tampering".

### Cited Findings
- NTFS stores eight timestamps per file in its MFT entry: four in $STANDARD_INFORMATION (SI) and four in $FILE_NAME (FN). Each is in 100 ns units since 1601-01-01 UTC, so the values do not depend on time zone or DST. — [Bouma et al. 2023](https://cs.ou.nl/members/hugo/papers/ares23.pdf)
- FN can only be modified by the Windows kernel, so it is the usual reference point against user-modifiable SI. — [Bouma et al. 2023, via search summary](https://cs.ou.nl/members/hugo/papers/ares23.pdf); [ERCIM News 129 (Luh & Galhuber)](https://ercim-news.ercim.eu/en129/special/timestamp-patterns-in-windows-forensics). ERCIM says FN is "typically altered only by the Windows kernel."
- SANS (Hull, 2010) makes $SI vs $FN mismatch the main manipulation sign. An $SI creation time earlier than the system install date triggered the investigation. $SI times copied verbatim from another file (regedit.exe) were a tell, because Metasploit timestomp can clone times. Caveats: files moved from another NTFS volume or taken from install media inherit times legitimately, and access times are disabled by default from Vista onward. — [SANS blog, Hull 2010](https://www.sans.org/blog/digital-forensics-detecting-time-stamp-manipulation/)
- SetFileTime sets only SI-created, SI-modified and SI-accessed, "in whole seconds". The authors say three whole-second values are "in practice, a strong indication of tampering." NtSetInformationFile can set the same values at full precision. Timestomp uses NtSetInformationFile but still limits values to full seconds, which stands out against the 100 ns native resolution. Bouma et al. caveat this: "most operations could theoretically result in such values." — [Bouma et al. 2023, §5.4, Table 7](https://cs.ou.nl/members/hugo/papers/ares23.pdf)
- Galhuber & Luh (summarized by Bouma et al.): many applications have their own timestamp effects that match no standard file operation, but "most timestamp tools have telltale limitations (e.g., setting timestamps to full seconds)." — [Bouma et al. 2023](https://cs.ou.nl/members/hugo/papers/ares23.pdf). Galhuber & Luh evaluated seven third-party forgery tools plus a custom PowerShell script and identified the tool used in most cases. — [Univie eprints abstract](https://eprints.cs.univie.ac.at/7091); [ERCIM](https://ercim-news.ercim.eu/en129/special/timestamp-patterns-in-windows-forensics). [UNVERIFIED: I did not read the full Galhuber & Luh rule list.]
- Palmbach & Breitinger (2020) propose four further NTFS/Windows artifacts for proving forgery: $UsnJrnl, LNK files, prefetch and event logs. Earlier work had focused on $MFT and $LogFile. "None of the artifacts analyzed can withstand active exploitation." — [Augsburg OPUS abstract](https://opus.bibliothek.uni-augsburg.de/opus4/frontdoor/index/index/docId/117569)
- Ding & Zou (2011) use the Windows Registry as an independent cross-reference source, with timestamp rules derived for it, to detect manipulation. Cho (2013) uses $LogFile: when a rule is violated, $LogFile can conclusively show when the forgery happened. — [Bouma et al. 2023 related work](https://cs.ou.nl/members/hugo/papers/ares23.pdf)
- Chow et al. (2007) introduced NTFS "timestamp rules" per operation and warned against applying them without considering forgery. Bang et al. (2009) added FN and FAT. Bang et al. (2011) covered Windows 2000 through 7 and found application-specific effects, for example Notepad vs MS Word saves. — [Bouma et al. 2023](https://cs.ou.nl/members/hugo/papers/ares23.pdf); [Bang 2011 abstract](https://scholar.korea.ac.kr/handle/2021.sw.korea/112698)
- Bouma et al. use operation-timing constraints that work as consistency rules. An operation cannot end before it starts. Under a monotonic clock, new opstart/opend values must be at or after timestamps carried from the previous state. All timestamps set to opstart in one operation must be equal. — [Bouma et al. 2023 §6](https://cs.ou.nl/members/hugo/papers/ares23.pdf)
- Legitimate "anomaly" generators, from Bouma et al.:
  - File tunneling: metadata of a deleted or renamed file, including timestamps, is cached for about 15 s by default and passed to a new file created with the same name. "Safe save" editors therefore keep an old creation time.
  - Last-access updating: off by default on Vista, 7, 8 and early Windows 10. On by default from Windows 10 build 1607 for volumes under 128 GB. Writes can be delayed by up to an hour.
  - Copy and cross-volume move: the copy gets a new creation time but keeps the source's modification time (src.SI2), so created > modified is normal for copies.
  — [Bouma et al. 2023 §5, Table 3](https://cs.ou.nl/members/hugo/papers/ares23.pdf)
- Precision fingerprints: FAT keeps three timestamps. Creation has 10 ms resolution, modification 2 s resolution and access is a date only (1 day). There is no time-zone information. exFAT has 10 ms for both creation and modification and 2 s for access. Copying from FAT or exFAT to NTFS leaves "recognizable traces of the file's origin" in the precision. — [Bouma et al. 2023 §5.1](https://cs.ou.nl/members/hugo/papers/ares23.pdf)
- exFAT's 10 ms comes from the Created10msIncrement and LastModified10msIncrement fields, which refine the 2 s base. exFAT carries a UTCOffset field per directory entry, whose validity depends on its most significant bit. Nordvik & Axelsson found "substantial inconsistencies" between Windows, macOS and Linux exFAT drivers and between forensic tools (Autopsy, X-Ways, EnCase, FTK Imager). — [Autopsy issue #7886 (Nordvik)](https://www.github.com/sleuthkit/autopsy/issues/7886); [NTNU Open record](https://ntnuopen.ntnu.no/ntnu-xmlui/handle/11250/3057343?show=full); [Bouma et al. 2023](https://cs.ou.nl/members/hugo/papers/ares23.pdf)
- ext4 extends most inode timestamps to 64 bits but keeps deletion time (dtime) at 32-bit, 1 s precision. Singh & Gupta identify per-operation timestamp patterns on ext4 and NTFS. — [Singh & Gupta 2019](https://link.springer.com/content/pdf/10.1007/978-3-030-28752-8_9.pdf)
- On ext3/ext4, `touch` can change atime and mtime but not the creation time (crtime). A modified time earlier than the creation time is flagged as suspicious, and debugfs-based edits left inconsistent fields. This is a SANS student research paper (2025), a supporting source only. — [SANS.edu "Breaking Time"](https://www.sans.edu/cyber-research/breaking-time-methods-artifacts-forensic-detection-timestomping-fat32-ext3-ext4-file-systems/)
- Implicit timing: database sequence numbers, log line numbers and similar values encode order without a timestamp. Dreier et al. put each source in its own time domain and link them into a partial-order "hyper timeline." This implicit data can survive when timestamps are altered. — [Dreier et al. 2024, talk page](https://citation.thinkst.com/talk/89934). Vanini et al. summarize it as "inconsistencies between timestamps and implicit timing information, such as sequence numbers" indicating tampering, and list Willassen (2008) and Marrington et al. (2011) as causal-relationship checks. — [Vanini et al. arXiv:2501.00175](https://arxiv.org/html/2501.00175v1)
- Willassen treats historical clock settings as hypotheses, tested against a model of the actions that set timestamps. He proposes two consistency tests that need no external timestamps. The method can show antedating through causality violations. External correlation (for example a CDR) helps only when legally available. — [Springer chapter](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7); [Vanini et al.](https://arxiv.org/html/2501.00175v1)
- I found no paper that tests MFT-record-number or inode-number order vs creation time as a forgery detector. The search returned no such work (see Gaps). The DFRWS 2018 EU paper on ext4 timestamp-based data hiding (Göbel & Baier) shows that the nanosecond field of ext4 timestamps can be abused to hide data. — [DFRWS 2018 EU PDF](https://dfrws.org/sites/default/files/session-files/2018_EU_paper_anti-forensics_in_ext4_on_secrecy_and_usability_of_timestamp-based_data_hiding.pdf). [UNVERIFIED author attribution; title from URL.]

### Inferences (rule designs for a file-listing-only tool)

**Which rules need only a listing:** F1, F2, F3, F4 and F5 below. $SI/$FN, $LogFile, $UsnJrnl, LNK, prefetch and registry cross-checks all need a raw image or OS artifacts, so they cannot run on a handset CSV. Write that in the tool's limitations section.

**F1. Precision fingerprint per volume or directory (about 1 day).**
- Inputs: path, mtime (and ctime/atime) at the best precision the CSV gives. First detect what precision the CSV preserves: if every value has `.000`, the listing itself is second-resolution and F1 must be disabled.
- Rule: group files by top-level storage root (internal `/data/media/0`, SD card `/storage/XXXX-XXXX`, and so on). Compute the fraction-of-second distribution per group. Expected patterns:
  - ext4/f2fs (Android internal): close to uniform nanoseconds.
  - exFAT SD card: mtime fraction is a multiple of 10 ms.
  - FAT32: mtime even seconds, fraction 0.
  - NTFS: 100 ns ticks.
- Flag files whose fraction matches neither their group's grid nor the native grid, or whose fraction is exactly 0 when the group is ns-uniform. On an ns-resolution FS a natural `.000000000` has probability about 1e-9 per file, so even a handful is notable. Report the count as k of N with the binomial expectation.
- False-alarm risks:
  - Files copied in via MTP/adb, unzipped, restored from backup or synced from cloud often keep second-resolution times from the source. Downloads and WhatsApp media saved by apps that call `setLastModified(ms)` get millisecond precision (fraction multiple of 1 ms). [UNVERIFIED Android behavior, based on Java's `File.setLastModified(long ms)` API.]
  - FAT/exFAT origin traces are legitimate (Bouma).
  - Extraction tools may truncate.
- Mitigation: score only files whose whole-second times contradict their directory's dominant grid, and show the directory baseline.

**F2. ctime/mtime causality (POSIX listings with ctime) (about half a day).**
- Rule: on Unix-like file systems ctime is the inode-change time and cannot be set by `touch` or utimes. Any utimes() call updates ctime to "now". Therefore:
  - flag `mtime > ctime + tolerance` (impossible without clock change or raw editing);
  - flag files where mtime is old but ctime is clustered at one instant shared with many other unrelated files ("batch touch" signature);
  - flag ctime later than extraction time.
- Inputs: mtime, ctime, extraction time.
- False-alarm risks:
  - On Windows-origin CSVs "ctime" means creation time. Detect the semantics from the source tool or OS before applying.
  - chmod, chown, rename, link-count changes, media scanner tag writes and restore operations also update ctime, so clustered ctimes after a backup restore or OS upgrade are benign.
  - A tolerance of 1-2 s is needed for clock granularity.
- Basis: the SANS ext4 finding that `touch` cannot alter crtime, plus Bouma's monotonic-clock opstart constraint. The ctime-cannot-be-set claim is standard POSIX semantics. [UNVERIFIED: no paper fetched.]

**F3. Name-sequence vs time-order inversion (about 1 day). This is the strongest listing-only rule.**
- Inputs: path and mtime. Optionally the EXIF DateTimeOriginal (see E3).
- Rule:
  1. Parse counters from filenames per (directory, prefix pattern). Patterns include `IMG_0401`, `DSC_1234`, `IMG_20240305_142233`, `VID-20240305-WA0007`, `PTT-...-WA0012`, `Screenshot_20240305-142233` and `CallRecording_...`.
  2. For pure counters, sort by counter and compute Kendall tau against mtime. List each adjacent pair (n, n+1) where `time(n+1) < time(n) - tol`.
  3. For filenames that embed a timestamp (`IMG_YYYYMMDD_HHMMSS`, `Screenshot_...`), compare the name-time to mtime directly. The name is written at capture, so mtime earlier than the name-time is impossible without manipulation or clock change. mtime later than the name-time is normal after an edit.
  4. For WhatsApp `-WA####` counters, the number resets per day, so check order only within the same date in the name.
- Interpretation: under Dreier et al.'s framing, the counter is an independent "time domain". A single file out of order inside an otherwise monotone run is a backdating candidate. A whole block shifted by a constant offset suggests a clock change (Willassen).
- False-alarm risks:
  - Counter rollover (9999 to 0001, or Panasonic's 0999).
  - Counter reset after card format or a camera settings reset.
  - Multiple cameras or phones writing to the same folder.
  - Burst modes with identical seconds.
  - Files edited later (mtime greater than capture, which is benign in that direction).
  - Copies from another device arriving in name order but at copy time.
  - DST or time-zone change on the device.
- Mitigation: flag only inversions, never forward jumps. Report the minimal set of files whose removal makes the sequence monotone (longest increasing subsequence, O(n log n)). This gives a defensible "these k files are out of order" statement.

**F4. Impossible or epoch values (about half a day).**
- Flag:
  - mtime earlier than the device model's release date, the OS install or first-boot evidence, or the creating app's release date (WhatsApp folder files before 2009);
  - mtime after the extraction time;
  - sentinel values: 1970-01-01, 1980-01-01 (FAT epoch), 2000-01-01, 1601-01-01 and GPS-week-rollover dates, all of which indicate a reset clock.
- Basis: Hull's "SI creation time older than the system." — [SANS](https://www.sans.org/blog/digital-forensics-detecting-time-stamp-manipulation/)
- False-alarm risks: files from older devices restored or migrated to the phone, and a dead RTC battery on cameras or DVRs. These are benign clock faults, not forgery. Label them "clock fault or manipulation".

**F5. Cloned-time detection (about half a day).**
- Flag groups of two or more unrelated files (different directories or types) that share an identical full-precision mtime (and ctime/atime).
- Basis: timestomp's copy-times-from-file mode, from Hull. — [SANS](https://www.sans.org/blog/digital-forensics-detecting-time-stamp-manipulation/)
- False-alarm risks:
  - archive extraction and `cp -p`/rsync, which assign identical times;
  - second-resolution listings, where collisions are common;
  - sidecar files (.thm, .xmp) written in the same tick.
- Use it only when precision is 1 ms or finer.

**Rules that need more than a listing (document as out of scope):** $SI < $FN, $LogFile/$UsnJrnl, LNK and prefetch vs MFT, and registry vs file times (Ding & Zou). The full Bouma "possible histories" reasoner needs all eight NTFS timestamps.

### Gaps
- No paper found that validates MFT record number or inode number order vs creation time as a forgery detector. Allocation reuse (freed MFT records and inodes are reused, and ext4's Orlov allocator spreads inodes across block groups) makes this weak in principle. I could not find empirical false-positive rates, so treat it as an unvalidated heuristic, and do not implement it from a listing, which has no inode numbers anyway.
- No published false-positive rate for the "whole seconds" timestomp tell on mobile (Android ext4/f2fs/sdcardfs/FUSE) file systems. The Android-specific claims in F1 come from background knowledge [UNVERIFIED].
- I could not read the full texts of Galhuber & Luh 2021, Palmbach & Breitinger 2020 (the server refused the connection), Ding & Zou 2011 or Nordvik & Axelsson 2022. The rule details attributed to them come from abstracts and Bouma et al.'s summaries.
- Oh, Lee & Hwang (2024, IEEE Access) reportedly argue that NTFS-journal-based detection is most effective. This was seen only in a search snippet [UNVERIFIED].

---

## Q2. EXIF-internal consistency (DateTimeOriginal / CreateDate / ModifyDate / GPS time / SubSec / OffsetTime; counters and shutter count)

### Takeaway
No peer-reviewed paper was found that formalizes field-level EXIF time consistency rules. The literature either fingerprints header structure (Kee, Johnson, Farid 2011) or checks content against time (Padilha et al.; Chen & Ghosh CVPR-W 2017, both out of scope). The field rules below rest on the Exif standard's semantics and practitioner sources, so the tool should present them as "internal inconsistency" findings. The most robust signal is the GPS-UTC vs local+offset comparison. Header structure matching (did a non-camera writer touch the file) is the second.

### Cited Findings
- Kee, Johnson & Farid (2011, IEEE TIFS) built a camera "signature" from JPEG quantization tables, Huffman codes, thumbnail parameters and EXIF format/count. It was highly distinct across 1.3 million images from 773 cameras and phones. Individual components are not distinct, but combined they are. A forger who rewrites with matching parameters (for example via jhead) can evade it. — [Farid PDF](https://farid.berkeley.edu/downloads/publications/tifs11a.pdf); [MIT page](https://people.csail.mit.edu/kimo/publications/jpeg)
- GPSDateStamp/GPSTimeStamp can be compared with DateTimeOriginal. A practitioner forum states that GPS date/time should equal DateTime adjusted by the UTC offset. — search summary of [ExifTool FAQ](https://exiftool.org/faq.html) and [ExifTool forum](https://exiftool.org/forum/index.php?msg=33451). [Practitioner source; GPS time is UTC per the Exif spec, UNVERIFIED against the spec text here.]
- Inconsistent EXIF fields can be specific to a camera make or model rather than evidence of tampering. EXIF is widely regarded as weak evidence that can be faked without suspicious traces. — search summaries of [FotoForensics tutorial](https://fotoforensics.com/tutorial.php?tt=meta) and the [Farid-hosted TIFS paper](https://farid.berkeley.edu/teaching/ist19/resources/06412639.pdf)
- DCF (JEITA CP-3461) file numbers run 0001-9999 per directory (Panasonic: 0001-0999). Files that share a number form one DCF object, for example the RAW and JPEG of one shot. File order and chronological order are distinct playback modes and can differ. — [Wikipedia: DCF](https://en.wikipedia.org/wiki/Design_rule_for_Camera_File_system); [USPTO 8301012](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/8301012)
- Content-aware temporal verification (Padilha et al., IEEE TIFS) and weather-consistency checks (Chen & Ghosh, CVPR 2017 workshops) exist, but they are ML- or content-based and out of scope. — [arXiv 2103.04736](https://arxiv.org/abs/2103.04736v2); [CVF PDF](https://openaccess.thecvf.com/content_cvpr_2017_workshops/w28/papers/Davis_Detection_of_Metadata_CVPR_2017_paper.pdf)

### Inferences (rule designs). Exif field semantics below are from background knowledge of Exif 2.3/2.31 and ExifTool tag names [UNVERIFIED against the spec text in this session].

**E1. Triple-date order (about half a day).**
- Inputs: DateTimeOriginal (0x9003, capture time), CreateDate/DateTimeDigitized (0x9004) and ModifyDate/DateTime (0x0132).
- Rule:
  - For camera-original JPEGs, DTO == CreateDate exactly. Flag a mismatch, since scans and some phones differ legitimately.
  - Flag `ModifyDate < DTO` as impossible.
  - Flag `ModifyDate > DTO` together with a Software tag that is not the camera firmware (Photoshop, Snapseed, GIMP, ExifTool, "Picasa" and so on) as edited after capture. This is not proof of backdating.
  - Flag a backdating pattern: DTO earlier than ModifyDate while the file mtime or the name-embedded time (F3) is near ModifyDate.
- False-alarm risks: some phones write all three identically even after in-camera edits. Some apps update only ModifyDate. Screenshots often lack DTO.

**E2. GPS UTC vs local time (about 1 day, most robust).**
- Inputs: DTO, OffsetTimeOriginal (0x9011, Exif 2.31+, for example "+05:30"), GPSDateStamp plus GPSTimeStamp (UTC).
- Rule:
  - Compute `DTO - OffsetTimeOriginal` (as UTC) and compare it with the GPS UTC.
  - Flag `|delta| > tolerance`. Tolerance should be about 2-5 s for phones that use the fix time. For GPS-cached cameras it can be minutes to hours, because GPS time is the last fix, not the capture time.
  - If OffsetTime is missing, test whether delta is within 60 s of a whole-quarter-hour multiple. If it is, accept it as a timezone and infer the offset. Then check that the inferred offset is plausible for the case (IST +05:30). Do not use GPS coordinates; the inferred offset alone is enough.
  - A delta that is not near a quarter-hour multiple, or an offset implausible for the case, indicates DTO was edited without updating the GPS tags. Editors often change one group only.
- False-alarm risks:
  - Stale GPS fixes.
  - Phones writing GPS time with seconds truncated.
  - Travel across time zones.
  - Cameras with no GPS that receive it from a companion app at transfer time.
  - DST.
  - Some devices write GPSTimeStamp in local time (vendor bug).

**E3. SubSecTime / precision sanity (about half a day).**
- Inputs: SubSecTimeOriginal, SubSecTimeDigitized and SubSecTime.
- Rule:
  - A camera writes these with consistent digit counts per model, for example "123" (3 digits) or "12" (2 digits).
  - Flag a file whose SubSec length differs from the other images of the same Make/Model in the case.
  - Flag files where SubSec is missing but present on all siblings.
  - Flag SubSecTimeOriginal != SubSecTimeDigitized when the parent DTO == CreateDate.
  - For burst sequences, (DTO, SubSec) must strictly increase with the file counter.
- False-alarm risks: firmware updates change the format. Multiple apps (stock camera vs WhatsApp camera vs third-party) on one phone produce different formats. Group by Make + Model + Software.

**E4. Counter vs capture time (about 1 day). Extends F3 to EXIF.**
- Inputs: DCF file number from the filename, or an EXIF counter where present (ImageNumber 0x9211, maker-note ShutterCount or ImageCount on Canon, Nikon and Sony bodies), plus DTO.
- Rule:
  - Order by counter and require DTO to be non-decreasing, using the longest-increasing-subsequence outlier method from F3.
  - Shutter count is a camera-lifetime counter that is never reset by a card format, so it is stronger than the file number. A photo whose DTO is earlier than that of a photo with a lower shutter count is backdated, or the camera clock was changed.
  - A whole block offset suggests a clock change (Willassen-style hypothesis: estimate one offset per block).
- False-alarm risks:
  - Multiple bodies in one case (group by Make, Model and SerialNumber/BodySerialNumber).
  - Shutter count not incremented for electronic-shutter or video frames on some bodies.
  - Phones usually have no shutter count.
  - Clock resets after battery removal.
- Citation status: no research paper on shutter-count chronology was found (see Gaps).

**E5. Header provenance (about 1 day).**
- Inputs: the JPEG headers. Hash the quantization tables, list markers, IFD tag order and count, and thumbnail dimensions.
- Rule: compare each image with the case's other images of the same Make and Model. An image claiming the same model but with different quantization tables or tag order was resaved by software. In that case its EXIF times were potentially rewritten, so lower trust in E1-E4 for that file.
- This is a lightweight, deterministic version of Kee et al. 2011.
- False-alarm risk: firmware updates, different quality settings, and messaging apps that recompress (WhatsApp strips or re-encodes EXIF). Use case-internal baselines only.

### Gaps
- No peer-reviewed study found of field-level EXIF time-consistency rules, with error rates, across phone vendors.
- No academic work found on shutter-count or ImageNumber consistency as a chronology check. The DCF and maker-note semantics come from the standard, patents and background knowledge [UNVERIFIED for specific vendors].
- Vendor quirks in GPS time (local vs UTC) and SubSec formats are not documented in any source I could verify.

---

## Q3. Chat and log ordering (WhatsApp .txt exports, call/SMS CSVs, DVR logs): out-of-order messages, minute resolution, edited/deleted markers

### Takeaway
Academic WhatsApp forensics (Anglano 2014) works on the msgstore.db SQLite database, not the .txt export. The export is explicitly not an evidence-preservation format. It is minute-resolution and trivially editable, so the strongest deterministic checks on it are internal-order (implicit timing) and format-consistency checks. The real opportunity is Dreier et al.'s idea: line order in the export, row order and IDs in call and SMS CSVs, and DVR log line numbers are each an independent "time domain" whose disagreements with the printed timestamps are evidence.

### Cited Findings
- Anglano (2014) decoded WhatsApp artifacts on Android, including the message database, contacts DB and logs. It showed how they "can be correlated to infer when messages were exchanged and which users exchanged them." The work used the YouWave emulator, validated against real phones. — [arXiv 1507.07739](https://arxiv.org/abs/1507.07739); [Digital Investigation record](https://iris.uniupo.it/handle/11579/50360)
- A 2025 systematic review (IJERT, a low-tier venue) states that the WhatsApp export (.txt or zip with media) "was not designed as a way to preserve evidence." It names timestamp tampering and conversation integrity as key issues, and the lack of benchmark datasets as an open problem. — [IJERT](https://www.ijert.org/evidence-from-whatsapp-conversations-under-manipulation-a-systematic-review-of-forensic-techniques-challenges-and-future-directions-ijertv15is061193). [Weak venue; supporting only.]
- WhatsApp screenshots and exports are easy to obtain but susceptible to manipulation, citing a Black Hat USA 2019 demonstration. — [Kyushu Univ. paper](https://catalog.lib.kyushu-u.ac.jp/opac_download_md/7172316/pp516-524.pdf)
- Implicit order (sequence numbers, log line numbers) survives timestamp edits and can be used to detect them. — [Dreier et al. 2024](https://citation.thinkst.com/talk/89934); [Vanini et al. 2025](https://arxiv.org/html/2501.00175v1)
- Vanini et al. list tamper-resistance factors for judging artifacts: permissions, integrity checks, software availability, position in the software stack, implicit timing information and encryption/format. A plain-text export scores low on almost all of them. — [arXiv:2501.00175](https://arxiv.org/html/2501.00175v1)

### Inferences (rule designs). WhatsApp export format details are from background knowledge [UNVERIFIED in this session]. The format varies by OS, locale and app version: Android "dd/mm/yy, HH:MM - Name: text"; iOS "[dd/mm/yy, HH:MM:SS] Name: text", where iOS includes seconds.

**C1. Line-order monotonicity (about half a day).**
- Inputs: the .txt export.
- Rule:
  1. Parse (line_index, timestamp). The export is written in database order (by sort ID).
  2. Flag any message whose timestamp is earlier than its predecessor's by more than the resolution, which is 60 s on Android and 1 s on iOS.
  3. Classify each flag:
     - an isolated single-line inversion is a manual edit or insertion candidate;
     - a step that shifts all later lines by a constant is a device clock change;
     - an inversion at date-header or line-wrap boundaries is a parser artifact.
- False-alarm risks:
  - Messages composed offline are stamped at send or receive time and can legitimately appear out of order relative to the other party's messages. WhatsApp orders by server or receipt and may display sender time [UNVERIFIED].
  - Device clock changes.
  - DST transitions repeat an hour.
  - Merged exports from two devices.

**C2. Format-fingerprint consistency (about 1 day).**
- Rule: learn the export's dominant line grammar, then flag lines that deviate from it:
  - date order (dd/mm vs mm/dd), 12-hour vs 24-hour clock, AM/PM casing;
  - the Unicode narrow no-break space (U+202F) before AM/PM that newer exports use [UNVERIFIED];
  - LRM/RLM marks;
  - the separator character;
  - presence of seconds;
  - name rendering (contact name vs phone number format).
- Hand-inserted lines are typically typed with ordinary spaces and ASCII and break the grammar.
- Also check that system messages ("Messages and calls are end-to-end encrypted", "<Media omitted>", "This message was deleted", "<This message was edited>", "You deleted this message") use the exact locale string of the rest of the file.
- False-alarm risks:
  - Exports re-saved through a text editor that normalizes whitespace or encoding (a CRLF/BOM change affects all lines, not one).
  - Locale switched mid-history.
  - Multi-line messages.
  - Different app versions over a long chat history do not matter, because the export is regenerated at export time, so the format should be uniform. That makes this a relatively robust rule.

**C3. Edited/deleted marker logic (about half a day).**
- Rule:
  - A "This message was deleted" placeholder carries the original message's timestamp. So a reply quoting or responding to a deleted message is expected.
  - "<This message was edited>" markers can only appear on messages newer than the feature's launch (WhatsApp edit roll-out, May 2023 [UNVERIFIED date]).
  - Delete-for-everyone placeholders can only appear after the 2017 roll-out [UNVERIFIED].
  - Flag any marker with a timestamp before its feature existed. Also flag export lines whose sender is "You" when the export owner is known to be the other party.
- This is analogous to F4 (impossible values).
- False-alarm risk: low, but feature launch dates must be sourced precisely before use.

**C4. Cross-domain ordering against call and SMS logs and the DVR (about 1 day).**
- Inputs: call and SMS CSVs with row order and any _id or row number, plus the DVR log with line numbers.
- Rules:
  - Android `calls` and `sms` tables use an autoincrement `_id`. Sorted by _id, the `date` column should be non-decreasing apart from small inversions. Flag records whose _id rank and date rank differ by more than k positions. A row inserted later with a backdated date has a high _id but an old date. [UNVERIFIED that the CSV exporter preserves _id; check the tool's input. If only row order is present, use row order only if the exporter is known to export in _id order.]
  - SMS: `date` (received at the device) vs `date_sent` (sender's network time, for inbound). For inbound messages, `date_sent <= date + skew` (skew of minutes). A large negative gap, or date_sent after date, is a flag.
  - DVR log: line numbers are the implicit order. Flag timestamp inversions and gaps. Detect clock-set events (many DVRs log "time changed" or NTP sync lines) and segment the timeline at them, applying Willassen-style per-segment offsets rather than flagging every later line.
  - Cross-source: WhatsApp voice or video call system lines vs any call log, and photo capture (E2 UTC) vs chat "<Media omitted>" lines (media cannot be sent before capture, allowing for minute resolution). Each pair gives a causal constraint, A must happen before B. Report violations.
- False-alarm risks:
  - _id reuse after a database rebuild, or a backup restore that renumbers rows (a whole block shifts).
  - Dual-SIM merges.
  - Carrier-provided date_sent from badly set SMSCs.
  - DVR RTC drift, typically seconds per day, which accumulates. Fit a linear drift before flagging.

### Gaps
- No peer-reviewed study found on the WhatsApp .txt export specifically: its exact format variants, ordering semantics, or manipulation detection with measured accuracy. Anglano 2014 and the later literature analyze msgstore.db.
- No source verified for exactly how WhatsApp orders messages composed offline in the export (sender time vs receipt time). This determines C1's false-alarm rate and should be tested empirically.
- Android call/SMS provider schema details (_id autoincrement behavior, date_sent semantics) were not verified against a primary source in this session.

---

## Q4. Statistical approaches to timeline anomaly detection (inter-event distributions, Benford-like tests): what is robust and what produces false alarms

### Takeaway
I found no peer-reviewed validation of Benford's law on file timestamps or inter-event times in forensic timelines. The evidence is a patent claim and a speculative blog post, and theory warns that Benford needs data spanning several orders of magnitude, which timestamp digits do not. Do not implement Benford as an evidentiary rule. The robust "statistical" checks are simple, calibrated null models: the precision-fraction distributions (F1), human diurnal activity, the inter-event gap distribution for "too-regular" spacing, and rank-correlation between implicit and explicit order (F3, C4). Each should be reported with an expected count under a stated null, not as a p-value verdict.

### Cited Findings
- A patent application claims that inter-arrival times of network packets and log characters conform to Benford's law and applies it to anomaly detection. This is an inventor's assertion, not peer-reviewed. — [USPTO 9058285](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/9058285)
- CMU SEI suggests that deviation from Benford in network traffic could flag insider threats, conditional on the data conforming to Benford's assumptions. It is a hypothesis, not a demonstrated method. — [SEI blog](https://www.sei.cmu.edu/blog/benfords-law-potential-applications-insider-threat-detection/)
- Analysts must know when Benford's law should and should not be expected in real data. — [Miller et al., "The Mathematics of Benford's Law: A Primer," arXiv:1909.07527](https://arxiv.org/pdf/1909.07527)
- There is research on robust inference under Benford's law in the presence of contamination. — [arXiv:2507.08650](https://arxiv.org/pdf/2507.08650). I did not check whether it covers timestamps.
- Timestamp-forgery tools leave distinguishable low-level patterns, for example whole-second values. This is the statistically robust "digit" signal, the fractional part rather than the leading digit. — [Bouma et al. 2023](https://cs.ou.nl/members/hugo/papers/ares23.pdf)
- Implicit-vs-explicit order disagreement is the recommended tamper signal in recent DFRWS work. — [Dreier et al. 2024](https://citation.thinkst.com/talk/89934); [Vanini et al.](https://arxiv.org/html/2501.00175v1)
- Clock drift and clock adjustment are major benign sources of timestamp inconsistency and should be modeled before calling tampering. — [Schatz et al. 2006 and Willassen 2008, via Bouma et al.](https://cs.ou.nl/members/hugo/papers/ares23.pdf); [Willassen chapter](https://link.springer.com/chapter/10.1007/978-0-387-84927-0_7)

### Inferences (robust vs fragile)
- **Robust, implement these:**
  - S1, fractional-second distribution per device or volume (F1). Test the fraction of exact-zero fractions against the expected 1/resolution with an exact binomial test, and also check the 2 s or 10 ms grids.
  - S2, Kendall tau and longest-increasing-subsequence outliers between implicit order (filename counter, _id, line number, shutter count) and timestamps (F3, E4, C1, C4).
  - S3, change-point detection on (implicit index, timestamp) residuals to separate a clock step (one change point with a constant offset afterwards) from isolated insertions. A piecewise-constant offset fit (Willassen-style hypothesis segments) is deterministic. Score each candidate file by how much one offset explains the data.
  - S4, linear drift fit for DVRs before gap or inversion tests.
- **Moderately robust, use as context only:**
  - S5, diurnal profile. Build the hour-of-day histogram of user-driven events (outgoing calls, sent messages, captured photos). Flag clusters at hours where the subject otherwise has no activity, for example many photos at 03:00 local, as a time-zone or clock-error hint. False alarms: shift workers, travel, DST. Never use it alone.
  - S6, too-regular spacing. Hand-backdated sequences often have round-minute or equal gaps (every 5:00). Test the distribution of seconds-of-minute (uniform expected on second-resolution sources) and repeated identical gaps. False alarms: scheduled or automatic events (backups, alarms, auto-recorded calls, DVR segments on fixed intervals, which are regular by design).
- **Fragile, do not implement as evidence:**
  - Benford first-digit tests on epoch timestamps, which span far less than one order of magnitude, so leading digits are nearly constant.
  - Benford on inter-event gaps. Gaps are heavy-tailed and could roughly fit, but no forensic validation or false-positive rate exists, and conversation bursts and app batching distort them.
  - Generic ML or outlier scores. They are not deterministic in spirit and are hard to explain in court.
  - p-values from many simultaneous tests without multiplicity control. With thousands of files, "1-in-1000" events occur by chance. Report expected-vs-observed counts and apply Bonferroni or report per-test family.

### Gaps
- No peer-reviewed forensic study found that measures false-positive rates of inter-event-time or Benford tests on device timelines. Any thresholds would need to be calibrated on the tool's own benign case corpus.
- No published baselines for fraction-of-second distributions on Android file systems or popular extraction tools (UFED, adb pull, MTP), so expected-rate parameters for S1 must be measured empirically.
