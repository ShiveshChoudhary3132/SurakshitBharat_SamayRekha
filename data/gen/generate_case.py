"""Synthetic case generator for SBIC/2026/DEMO-01.

Everything here is fictional and seeded. Run:  python data/gen/generate_case.py [--control] [out_dir]
Re-running produces byte-identical output.

Ground truth is the *true* IST time of each physical event. Each exhibit renders those
events through its device's (wrong) clock; the planted skews are recorded in
ground_truth.json so the solver can be scored.

Clocks:
  handset  (WhatsApp, call log, filesystem, camera EXIF)  +3 m 10 s   (one phone, one RTC)
  dvr      (shop CCTV recorder)                            -14 m 22 s
  telco_A  (operator CDR, server clock)                    0, authoritative
  bank_*   (three banks' statement servers)                 0, authoritative

Phone numbers use the +91 555xx range, which is not allocated to Indian mobiles.
The camera make/model "Kestrel K7 Pro" is invented.
"""
from __future__ import annotations

import csv
import io
import json
import random
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SEED = 20261207
CASE_ID = "SBIC/2026/DEMO-01"
CONTROL_CASE_ID = "SBIC/2026/CONTROL-01"
IST = timezone(timedelta(hours=5, minutes=30))

HANDSET_SKEW = timedelta(minutes=3, seconds=10)
DVR_SKEW = -timedelta(minutes=14, seconds=22)

DAY = datetime(2026, 11, 7, tzinfo=IST)

# Fictional persons and unallocated numbers only.
VICTIM = "Arjun Mehra"
ADVISOR = "Neha (Wealth Desk)"
VICTIM_NO = "+91 55501 20481"
ADVISOR_NO = "+91 55501 37731"
COURIER_NO = "+91 55502 84410"
CAMERA_MAKE, CAMERA_MODEL, CAMERA_FW = "Kestrel", "K7 Pro", "K7PRO-FW 12.0.3"


def t(h: int, m: int, s: int = 0, day_offset: int = 0) -> datetime:
    return DAY + timedelta(days=day_offset, hours=h, minutes=m, seconds=s)


def naive(dt: datetime) -> datetime:
    return dt.replace(tzinfo=None)


# ---------------------------------------------------------------------------------------------
# Photos: (name, true capture time IST, scene, dvr (channel, zone, corr) or None,
#          WA send: (sender, delay seconds) or None, has_exif, encoder)
# ---------------------------------------------------------------------------------------------
PHOTOS = [
    ("IMG_0401.jpg", t(10, 1, 40), "UPI payment screen photo", None, None, True, "camera"),
    ("IMG_0402.jpg", t(15, 38, 52), "Shopfront, shutter down", ("CH03", "shopfront", "SR-CORR-0402"),
     (VICTIM, 33), True, "camera"),
    ("IMG_0403.jpg", t(15, 39, 40), "Shop signboard", ("CH03", "shopfront", "SR-CORR-0403"),
     (VICTIM, 41), True, "camera"),
    ("IMG_0404.jpg", t(15, 41, 5), "Notice on shutter", ("CH03", "shopfront", "SR-CORR-0404"),
     None, True, "camera"),
    ("IMG_0405.jpg", t(15, 44, 18), "Building entrance", ("CH01", "entrance", "SR-CORR-0405"),
     (VICTIM, 27), True, "camera"),
    ("IMG_0406.jpg", t(16, 10, 12), "Parked scooter near shop", None, (VICTIM, 38), True, "camera"),
    # EXIF stripped by a sharing tool (camera quantisation kept, metadata gone).
    ("IMG_0407.jpg", t(12, 5, 9), "Receipt photo", None, None, False, "camera"),
    # Received over WhatsApp from the advisor: WA re-encoded it -> the mandatory false alarm.
    ("IMG_0408.jpg", t(11, 18, 30), "'SEBI certificate' image", None, (ADVISOR, 0), False, "whatsapp"),
]


# ---------------------------------------------------------------------------------------------
# Chat: (true IST time, sender, text, tag)
# ---------------------------------------------------------------------------------------------
def control_photos() -> list[tuple]:
    """Clean control set: the stripped photo keeps its EXIF. The WhatsApp-received photo stays:
    a re-encode by a messaging app is normal life, not a defect, and must not raise an alarm."""
    return [(n, cap, sc, dvr, send, True if n == "IMG_0407.jpg" else exif, enc)
            for n, cap, sc, dvr, send, exif, enc in PHOTOS]


def chat_script(rng: random.Random, photos: list[tuple] = PHOTOS, control: bool = False) -> list[dict]:
    msgs = [
        (t(9, 12, 14), ADVISOR, "Good morning sir, this is Neha from the wealth desk.", None),
        (t(9, 13, 2), ADVISOR, "Our Diwali bonus plan gives 18% in 21 days. Limited slots.", None),
        (t(9, 20, 41), VICTIM, "Is this SEBI registered?", None),
        (t(9, 22, 5), ADVISOR, "Yes sir fully registered. I will send the agreement PDF.", None),
        (t(9, 22, 50), ADVISOR, "agreement.pdf (file attached)", "attach_agreement"),
        (t(9, 41, 33), VICTIM, "OK I read it. How do I pay?", None),
        (t(9, 43, 10), ADVISOR, "Transfer to our escrow account, details below.\n"
                                "A/c name: Shree Ganesh Traders\nA/c no: XXXX7310\nIFSC: SBIN0XXXXXX",
         "escrow_details"),
        (t(10, 2, 18), VICTIM, "Sending first 50,000 now", None),
        (t(10, 7, 45), VICTIM, "Fwd SMS: Rs.50,000.00 debited from A/c XX4821 on 07-11-26. "
                               "UPI Ref 631104582217. Not you? Call 1800XXXXXXX", "sms_txn_1"),
        (t(10, 9, 3), ADVISOR, "Received sir. Your dashboard will update by evening.", None),
        (t(11, 18, 2), ADVISOR, "Here is our SEBI certificate for your trust sir", None),
        (t(12, 30, 0), ADVISOR, "Sir there is a bonus window today only. Add 2.5 lakh to unlock 25%.",
         None),
        (t(12, 51, 26), VICTIM, "Fine. Sending 2,50,000.", None),
        (t(12, 58, 12), VICTIM, "Fwd SMS: Rs.2,50,000.00 debited from A/c XX4821 on 07-11-26. "
                                "UPI Ref 631112907764. Not you? Call 1800XXXXXXX", "sms_txn_2"),
        (t(14, 41, 9), ADVISOR, "Did you complete the KYC upload?", "kyc_question"),
        (t(14, 52, 37), VICTIM, "Yes uploaded, check", "kyc_reply"),
        (t(15, 5, 0), VICTIM, "I am coming to your office near the market to sign.", None),
        (t(15, 41, 0), VICTIM, "Reached. Shutter is closed?", None),
        (t(16, 20, 15), VICTIM, "Neha please call back", None),
        (t(18, 2, 44), VICTIM, "My money? Nobody is picking up.", None),
        (t(9, 15, 30, day_offset=1), VICTIM, "I am going to the cyber cell.", None),
    ]
    for name, cap, _scene, _dvr, send, _exif, _enc in photos:
        if send:
            sender, delay = send
            msgs.append((cap + timedelta(seconds=delay) if sender == VICTIM else cap,
                         sender, f"{name} (file attached)", f"attach_{name}"))
    fillers = ["ok", "Thank you", "Please confirm", "Noted", "👍", "Sir?", "One minute"]
    for _ in range(14):
        base = t(rng.randint(9, 17), rng.randint(0, 59), rng.randint(0, 59))
        msgs.append((base, rng.choice([VICTIM, ADVISOR]), rng.choice(fillers), None))
    msgs.sort(key=lambda m: m[0])

    # PLANTED DEFECT (causal inversion): the KYC reply line is written right after the question
    # but its device timestamp is 11 minutes *earlier* (edited / reordered export).
    rows = [dict(true=m[0], sender=m[1], text=m[2], tag=m[3]) for m in msgs]
    if control:
        return rows
    q = next(r for r in rows if r["tag"] == "kyc_question")
    rep = next(r for r in rows if r["tag"] == "kyc_reply")
    rows.remove(rep)
    rep = dict(rep, shown=q["true"] - timedelta(minutes=11))
    rows.insert(rows.index(q) + 1, rep)
    return rows


def render_whatsapp(rows: list[dict], out: Path) -> list[dict]:
    lines = ["Messages and calls are end-to-end encrypted. No one outside of this chat, not even "
             "WhatsApp, can read or listen to them."]
    truth = []
    for r in rows:
        device_time = naive(r.get("shown", r["true"]) + HANDSET_SKEW)
        stamp = device_time.strftime("%d/%m/%y, %H:%M")
        body = r["text"].split("\n")
        first = len(lines) + 1
        lines.append(f"{stamp} - {r['sender']}: {body[0]}")
        lines.extend(body[1:])
        truth.append({"exhibit": out.name, "row": first, "rows": len(body), "raw_timestamp": stamp,
                      "sender": r["sender"], "tag": r["tag"], "true_ist": r["true"].isoformat(),
                      "device": "handset"})
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return truth


def render_dvr(rng: random.Random, out: Path) -> list[dict]:
    motions = [
        (t(9, 5, 11), "CH01", "entrance", None),
        (t(10, 30, 47), "CH02", "counter", None),
        (t(13, 2, 5), "CH01", "entrance", None),
        (t(16, 2, 33), "CH02", "counter", None),
        (t(18, 15, 0), "CH03", "shopfront", None),
    ]
    for _name, cap, _scene, dvr, _send, _exif, _enc in PHOTOS:
        if dvr:
            motions.append((cap, *dvr))  # recorder triggered at the moment the photo was taken
    for _ in range(18):
        motions.append((t(rng.randint(8, 20), rng.randint(0, 59), rng.randint(0, 59)),
                        rng.choice(["CH01", "CH02", "CH03"]),
                        rng.choice(["entrance", "counter", "shopfront"]), None))
    motions.sort(key=lambda m: m[0])

    lines = ["# HVR-8CH Event Log  model=HX-DVR-0816  fw=V3.4.92  (export)",
             "# time_source=LOCAL_RTC  ntp=disabled",
             f"{naive(t(8, 0, 0) + DVR_SKEW):%Y-%m-%d %H:%M:%S} SYS  BOOT  uptime=0"]
    truth = []
    for i, (true, ch, zone, corr) in enumerate(motions):
        stamp = naive(true + DVR_SKEW).strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"{stamp} {ch} MOTION_START zone={zone} sens=6" + (f" corr={corr}" if corr else ""))
        truth.append({"exhibit": out.name, "row": len(lines), "raw_timestamp": stamp, "channel": ch,
                      "corr": corr, "true_ist": true.isoformat(), "device": "dvr"})
        if i % 7 == 3:
            lines.append(f"{stamp} {ch} VIDEO_LOSS  dur=00:00:02")
    lines.append(f"{naive(t(20, 59, 59) + DVR_SKEW):%Y-%m-%d %H:%M:%S} SYS  HDD_OK")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return truth


# ---------------------------------------------------------------------------------------------
# Calls: handset call log (device clock, seconds) and operator CDR (server clock, minute).
# ---------------------------------------------------------------------------------------------
def call_script(control: bool = False) -> list[dict]:
    calls = [
        # (true start, direction, other party, duration s, in_handset_log, in_cdr, note)
        (t(9, 8, 31), "IN", ADVISOR_NO, 412, True, True, None),
        (t(9, 57, 12), "OUT", ADVISOR_NO, 186, True, True, None),
        (t(10, 19, 48), "IN", ADVISOR_NO, 95, True, True, None),
        (t(11, 2, 6), "OUT", COURIER_NO, 64, True, True, "ambiguous_dup_duration"),
        (t(11, 47, 55), "OUT", COURIER_NO, 65, True, True, "ambiguous_dup_duration"),
        (t(12, 40, 17), "IN", ADVISOR_NO, 233, True, True, None),
        (t(13, 14, 44), "OUT", ADVISOR_NO, 51, True, True, None),
        (t(14, 29, 3), "IN", ADVISOR_NO, 128, True, True, None),
        (t(15, 19, 26), "OUT", ADVISOR_NO, 302, True, True, None),
        (t(16, 22, 40), "OUT", ADVISOR_NO, 0, True, False, "missed / not connected"),
        (t(17, 5, 9), "OUT", ADVISOR_NO, 17, True, True, None),
        (t(18, 10, 58), "OUT", ADVISOR_NO, 22, True, True, None),
        (t(19, 33, 20), "IN", ADVISOR_NO, 145, False, True, "deleted from handset log"),
    ]
    if control:  # clean control: the call was never deleted from the handset log
        calls = [c[:4] + (True,) + c[5:6] + (None if c[6] == "deleted from handset log" else c[6],)
                 for c in calls]
    return [dict(true=c[0], dir=c[1], other=c[2], dur=c[3], in_log=c[4], in_cdr=c[5], note=c[6])
            for c in calls]


def render_calllog(calls: list[dict], rng: random.Random, out: Path) -> dict[int, int]:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["#", "Direction", "Number", "Name", "Timestamp (device)", "Duration (s)", "Status"])
    rows = {}
    n = 0
    for i, c in enumerate(calls):
        if not c["in_log"]:
            continue
        n += 1
        dur = max(0, c["dur"] + rng.choice([-1, 0, 0, 1])) if c["dur"] else 0
        name = "Neha Wealth" if c["other"] == ADVISOR_NO else ""
        w.writerow([n, "Incoming" if c["dir"] == "IN" else "Outgoing", c["other"], name,
                    naive(c["true"] + HANDSET_SKEW).strftime("%d-%m-%Y %H:%M:%S"), dur,
                    "Answered" if c["dur"] else "Not connected"])
        rows[i] = n + 1  # file line number (header is line 1)
    out.write_text(buf.getvalue(), encoding="utf-8", newline="")
    return rows


def render_cdr(calls: list[dict], out: Path) -> dict[int, int]:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    # Time-reference columns only. No cell / tower / IMEI columns by design.
    w.writerow(["RECORD_ID", "CALL_TYPE", "A_PARTY", "B_PARTY", "START_TIME", "DURATION_SEC"])
    rows = {}
    victim = VICTIM_NO.replace(" ", "").lstrip("+")
    k = 0
    for i, c in enumerate(calls):
        if not c["in_cdr"]:
            continue
        k += 1
        other = c["other"].replace(" ", "").lstrip("+")
        a, b = (victim, other) if c["dir"] == "OUT" else (other, victim)
        start = c["true"].replace(second=0)  # operator export truncates to the minute
        w.writerow([f"OPA{700000 + k}", "MOC" if c["dir"] == "OUT" else "MTC", a, b,
                    start.isoformat(timespec="minutes"), c["dur"]])
        rows[i] = k + 1
    out.write_text(buf.getvalue(), encoding="utf-8", newline="")
    return rows


# ---------------------------------------------------------------------------------------------
# Photos (Pillow, deterministic) + handset file listing
# ---------------------------------------------------------------------------------------------
STD_LUMA = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57,
            69, 56, 14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64,
            81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]
STD_CHROMA = [17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99,
              99, 99, 47, 66, 99, 99, 99, 99, 99, 99] + [99] * 32


def camera_qtables() -> list[list[int]]:
    """The fictional K7 Pro's own tables: not a scaled IJG table (that is the point)."""
    luma = [max(1, (v * 9 + 25) // 50) for v in STD_LUMA]
    chroma = [max(1, (v * 11 + 25) // 50) for v in STD_CHROMA]
    luma[0], luma[1], chroma[0] = 2, 2, 3  # vendor tweak -> distinctive fingerprint
    return [luma, chroma]


def draw_scene(name: str, scene: str, seed: int):
    from PIL import Image, ImageDraw

    r = random.Random(seed)
    img = Image.new("RGB", (1600, 1200), (r.randint(90, 160), r.randint(90, 160), r.randint(90, 160)))
    d = ImageDraw.Draw(img)
    for _ in range(40):
        x, y = r.randint(0, 1500), r.randint(0, 1100)
        d.rectangle([x, y, x + r.randint(40, 400), y + r.randint(40, 300)],
                    fill=(r.randint(0, 255), r.randint(0, 255), r.randint(0, 255)))
    d.rectangle([80, 1020, 1520, 1150], fill=(20, 20, 20))
    d.text((110, 1050), f"SYNTHETIC EXHIBIT  {name}  {chr(0x2014)}  {scene}", fill=(240, 240, 240))
    return img


def render_photos(out_dir: Path, media_dir: Path, photos: list[tuple] = PHOTOS) -> list[dict]:
    from PIL import Image

    truth = []
    for idx, (name, cap, scene, dvr, send, has_exif, enc) in enumerate(photos):
        img = draw_scene(name, scene, SEED + idx)
        path = out_dir / name
        if enc == "whatsapp":
            # WhatsApp re-encode: downscale, standard IJG tables at q~70, metadata dropped.
            img = img.resize((1280, 960))
            img.save(path, "JPEG", quality=70, optimize=False)
        else:
            kwargs = {"qtables": camera_qtables(), "subsampling": 2}
            if has_exif:
                exif = Image.Exif()
                stamp = naive(cap + HANDSET_SKEW).strftime("%Y:%m:%d %H:%M:%S")
                exif[0x010F], exif[0x0110], exif[0x0131], exif[0x0132] = \
                    CAMERA_MAKE, CAMERA_MODEL, CAMERA_FW, stamp
                if dvr:
                    exif[0x010E] = dvr[2]  # planted correlation id (synthetic set only)
                sub = exif.get_ifd(0x8769)
                sub[0x9003] = stamp  # DateTimeOriginal
                sub[0x9004] = stamp  # DateTimeDigitized
                kwargs["exif"] = exif.tobytes()
            img.save(path, "JPEG", **kwargs)
        if send:
            shutil.copyfile(path, media_dir / name)  # same bytes, as kept in the WA media folder
        truth.append({"exhibit": name, "true_ist": cap.isoformat(), "has_exif": has_exif,
                      "encoder": enc, "dvr_corr": dvr[2] if dvr else None,
                      "sent_over_whatsapp_by": send[0] if send else None, "device": "camera"})
    return truth


def render_file_listing(out_dir: Path, out: Path, photos: list[tuple] = PHOTOS) -> list[dict]:
    """UFDR-style file-system listing from the handset extraction (handset clock)."""
    import hashlib

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["Path", "Size", "SHA256", "Modified (device local)"])
    truth = []
    for name, cap, _scene, _dvr, send, _exif, enc in photos:
        data = (out_dir / name).read_bytes()
        if enc == "whatsapp":
            dev_path, when = f"/sdcard/WhatsApp/Media/WhatsApp Images/{name}", cap + timedelta(seconds=6)
        else:
            dev_path, when = f"/sdcard/DCIM/Camera/{name}", cap + timedelta(seconds=1)  # write lag
        w.writerow([dev_path, len(data), hashlib.sha256(data).hexdigest(),
                    naive(when + HANDSET_SKEW).strftime("%Y-%m-%d %H:%M:%S")])
        truth.append({"exhibit": out.name, "row": len(truth) + 2, "file": name,
                      "true_ist": when.isoformat(), "device": "handset"})
    out.write_text(buf.getvalue(), encoding="utf-8", newline="")
    return truth


AGREEMENT_LINES = [
    "INVESTOR AGREEMENT  (synthetic exhibit - fictional parties)",
    "",
    "Between: Shree Ganesh Traders (Wealth Desk)  and  Arjun Mehra (Investor)",
    "Plan: Diwali Bonus Plan",
    "Return: 18% on principal",
    "Lock-in period: 21 days",
    "Withdrawal: principal and return payable on day 21 on request",
    "Escrow account: Shree Ganesh Traders, A/c XXXX7310",
    "",
    "Signed electronically on 06-11-2026.",
]
AGREEMENT_EDITED = [ln.replace("Lock-in period: 21 days", "Lock-in period: 365 days")
                     .replace("payable on day 21 on request",
                              "payable after lock-in, at the firm's discretion")
                     for ln in AGREEMENT_LINES]


def render_agreement(ex: Path, media: Path, control: bool = False) -> dict:
    """Signed original arrives over WhatsApp (WA_media); the copy in the exhibit folder was
    edited after signing via an incremental update (page text + DocInfo, XMP untouched)."""
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).parent))
    import pdfgen

    common = dict(title="Investor Agreement - Diwali Bonus Plan",
                  created_pdf="D:20261106184000+05'30'")
    signed = pdfgen.signed_document(lines=AGREEMENT_LINES, producer="Kestrel DocSign 2.1",
                                    creator_tool="Kestrel DocSign 2.1",
                                    created_xmp="2026-11-06T18:40:00+05:30",
                                    signer="Shree Ganesh Traders", **common)
    edited = pdfgen.edit_after_signing(signed, lines=AGREEMENT_EDITED,
                                       producer="QuickPDF Editor 4.0", creator_tool="Kestrel DocSign 2.1",
                                       modified_pdf="D:20261108221500+05'30'", **common)
    (media / "agreement.pdf").write_bytes(signed)
    (ex / "agreement.pdf").write_bytes(signed if control else edited)
    if control:
        return {"exhibit": "agreement.pdf", "signed_bytes": len(signed), "defect": None,
                "original_copy": "identical to WA_media/agreement.pdf"}
    return {"exhibit": "agreement.pdf", "signed_bytes": len(signed), "edited_bytes": len(edited),
            "defect": "incremental update after signature: page text + DocInfo changed; "
                      "XMP still shows the signing date and producer",
            "original_copy": "WA_media/agreement.pdf (as received, signature covers whole file)"}


def render_bank(ex: Path, control: bool = False) -> dict:
    """Three statements in three layouts + the handset SMS inbox (see bankgen.py)."""
    sys.path.insert(0, str(Path(__file__).parent))
    import bankgen

    rng = random.Random(SEED + 8)  # own stream: other exhibits stay byte-identical
    stmts = bankgen.statements(rng, clean=control)
    for name, st in stmts.items():
        title = f"Statement {st['owner']['bank']} {st['owner']['acct'][-4:]}"
        (ex / name).write_bytes(bankgen.render_statement_pdf(st["pages"], title))
    sms_rows, sms_truth = bankgen.sms_inbox(HANDSET_SKEW, rng)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["#", "Sender", "Received (device)", "Body"])
    w.writerows(sms_rows)
    (ex / "sms_inbox.csv").write_text(buf.getvalue(), encoding="utf-8", newline="")
    vic = stmts["statement_victim.pdf"]["rows"]
    anchors = []
    for t_ in sms_truth:
        row = next(r for r in vic if r["ref"] == t_["ref"])
        anchors.append({"sms_row": t_["sms_row"], "statement": "statement_victim.pdf",
                        "locator": f"page:{row['page']}/table:1/row:{row['row']}",
                        "delivery_delay_s": t_["delay_s"]})
    return {"sms_anchors": anchors, "expected": bankgen.expected(stmts, clean=control),
            "statements": {k: {"rows": v["rows"], "reliable": v["reliable"], "device": v["bank_device"]}
                           for k, v in stmts.items()}}


def render_seizure_memo(ex: Path, control: bool = False) -> dict:
    """Scanned bilingual seizure memo (see memogen.py). Demo copy: two IMEI 1 digits swapped."""
    sys.path.insert(0, str(Path(__file__).parent))
    import memogen

    pdf, truth = memogen.render(control, SEED + 9)
    (ex / "seizure_memo.pdf").write_bytes(pdf)
    return truth


def main(out_dir: Path, control: bool = False) -> None:
    """Exhibits go to out_dir/exhibits (what the IO drops in); ground truth stays outside it.

    control=True writes the clean control case: same story, same clock skews, every planted
    defect removed (no reordered reply, no deleted call, no edit after signing, no stripped EXIF,
    no OCR-degraded statement page). `make eval` measures the false-alarm rate on it."""
    rng = random.Random(SEED)
    ex = out_dir / "exhibits"
    if ex.exists():
        shutil.rmtree(ex)
    media = ex / "WA_media"
    media.mkdir(parents=True)

    photo_spec = control_photos() if control else PHOTOS
    wa = render_whatsapp(chat_script(rng, photo_spec, control), ex / "WA_chat_export.txt")
    dvr = render_dvr(rng, ex / "DVR_events.log")
    calls = call_script(control)
    log_rows = render_calllog(calls, rng, ex / "call_log.csv")
    cdr_rows = render_cdr(calls, ex / "cdr_operator_A.csv")
    photos = render_photos(ex, media, photo_spec)
    listing = render_file_listing(ex, ex / "handset_file_listing.csv", photo_spec)
    agreement = render_agreement(ex, media, control)
    bank = render_bank(ex, control)
    memo = render_seizure_memo(ex, control)

    q = next(r for r in wa if r["tag"] == "kyc_question")
    a = next(r for r in wa if r["tag"] == "kyc_reply")
    planted = [] if control else [
        {"rule": "causal_inversion", "rule_id": "CAUS-001", "message_row": q["row"],
         "reply_row": a["row"], "exhibit": "WA_chat_export.txt"},
        {"rule": "cdr_call_missing_from_handset", "rule_id": "GAP-001",
         "cdr_row": next(cdr_rows[i] for i, c in enumerate(calls)
                         if c["note"] == "deleted from handset log"),
         "exhibit": "cdr_operator_A.csv"},
    ]
    if control:
        pramaan = {"agreement.pdf": {"expected": "Consistent"},
                   "IMG_0408.jpg": {"expected": "REVIEW", "planted": "WhatsApp re-encode (normal, not a defect)",
                                    "is_false_alarm": True},
                   **{f"IMG_040{i}.jpg": {"expected": "Consistent"} for i in (1, 2, 3, 4, 5, 6, 7)}}
    else:
        pramaan = {
            "agreement.pdf": {"expected": "Anomalous", "planted": agreement["defect"]},
            "WA_media/agreement.pdf": {"expected": "Consistent"},
            "IMG_0407.jpg": {"expected": "REVIEW", "planted": "EXIF stripped, camera tables kept"},
            "IMG_0408.jpg": {"expected": "REVIEW", "planted": "WhatsApp re-encode: the false alarm",
                             "is_false_alarm": True},
            **{f"IMG_040{i}.jpg": {"expected": "Consistent"} for i in range(1, 7)},
        }
    pramaan.update({f: {"expected": "INSUFFICIENT_DATA", "planted": "unsigned statement: nothing to test against"}
                    for f in ("statement_victim.pdf", "statement_mule1.pdf", "statement_mule2.pdf")})
    pramaan["seizure_memo.pdf"] = {"expected": "INSUFFICIENT_DATA",
                                   "planted": "scanned memo: no signature or earlier copy to test against"}
    genuine_call_pairs = [{"call_log_row": log_rows[i], "cdr_row": cdr_rows[i],
                           "ambiguous": calls[i]["note"] == "ambiguous_dup_duration"}
                          for i in range(len(calls)) if i in log_rows and i in cdr_rows]
    ground_truth = {
        "case_id": CONTROL_CASE_ID if control else CASE_ID, "seed": SEED, "synthetic": True,
        "control": control,
        "devices": {
            "handset": {"true_offset_ms": int(HANDSET_SKEW.total_seconds() * 1000)},
            "camera": {"true_offset_ms": int(HANDSET_SKEW.total_seconds() * 1000),
                       "note": "same phone, same RTC as handset"},
            "dvr": {"true_offset_ms": int(DVR_SKEW.total_seconds() * 1000)},
            "telco_A": {"true_offset_ms": 0, "trusted": True},
            **{d: {"true_offset_ms": 0, "trusted": True} for d in ("bank_CUBK", "bank_NGCB", "bank_DPBK")},
        },
        "undeclared_timezone_exhibits": ["WA_chat_export.txt", "DVR_events.log"],
        "seizure": memo,
        "planted_conflicts": planted,
        "pramaan": pramaan,
        "anchors": {
            "calllog_cdr": genuine_call_pairs,
            "sms_statement": bank["sms_anchors"],
            "note": "pairs flagged ambiguous are genuine but must be refused by the matcher "
                    "(two calls to the same number with durations within ±2 s)",
        },
        "calls": [{"true_ist": c["true"].isoformat(), "dir": c["dir"], "dur": c["dur"],
                   "note": c["note"], "call_log_row": log_rows.get(i), "cdr_row": cdr_rows.get(i)}
                  for i, c in enumerate(calls)],
        "photos": photos,
        "dhanjaal": bank["expected"],
        "statements": bank["statements"],
        "events": wa + dvr + listing,
    }
    (out_dir / "ground_truth.json").write_text(
        json.dumps(ground_truth, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {len(wa)} WA, {len(dvr)} DVR, {len(log_rows)} call-log, {len(cdr_rows)} CDR, "
          f"{len(photos)} photos, {len(listing)} file-listing rows to {ex}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--control"]
    ctl = "--control" in sys.argv[1:]
    default = Path(__file__).resolve().parents[1] / ("case_CONTROL-01" if ctl else "case_DEMO-01")
    main(Path(args[0]) if args else default, control=ctl)
