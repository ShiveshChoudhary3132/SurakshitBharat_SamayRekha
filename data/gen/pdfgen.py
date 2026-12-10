"""Minimal hand-written PDF builder for the synthetic case (deterministic, no extra deps).

Writes PDFs byte-by-byte so the planted structure is exact: a signature dictionary whose
/ByteRange covers revision 1, and an optional incremental update appended afterwards.
The /Contents of the signature is synthetic filler, NOT a real PKCS#7 signature.
"""
from __future__ import annotations

import hashlib


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def text_stream(lines: list[str]) -> bytes:
    ops = ["BT", "/F1 11 Tf", "14 TL", "72 760 Td"]
    for ln in lines:
        ops.append(f"({_esc(ln)}) Tj T*")
    ops.append("ET")
    return "\n".join(ops).encode("latin-1")


def stream_obj(data: bytes, extra: str = "") -> bytes:
    return f"<< /Length {len(data)} {extra}>>\nstream\n".encode() + data + b"\nendstream"


def xmp_packet(producer: str, create: str, modify: str, creator_tool: str) -> bytes:
    return f"""<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmlns:pdf="http://ns.adobe.com/pdf/1.3/">
   <xmp:CreateDate>{create}</xmp:CreateDate>
   <xmp:ModifyDate>{modify}</xmp:ModifyDate>
   <xmp:CreatorTool>{creator_tool}</xmp:CreatorTool>
   <pdf:Producer>{producer}</pdf:Producer>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>""".encode("utf-8")


def _xref(offsets: dict[int, int], full: bool) -> bytes:
    out = [b"xref\n"]
    if full:
        n = max(offsets) + 1
        out.append(f"0 {n}\n".encode())
        out.append(b"0000000000 65535 f \n")
        for i in range(1, n):
            out.append(f"{offsets[i]:010d} 00000 n \n".encode())
    else:
        for i in sorted(offsets):
            out.append(f"{i} 1\n{offsets[i]:010d} 00000 n \n".encode())
    return b"".join(out)


def build(objs: dict[int, bytes], *, root: int, info: int) -> bytes:
    buf = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for i in sorted(objs):
        offsets[i] = len(buf)
        buf += f"{i} 0 obj\n".encode() + objs[i] + b"\nendobj\n"
    xref_at = len(buf)
    buf += _xref(offsets, full=True)
    buf += (f"trailer\n<< /Size {max(objs) + 1} /Root {root} 0 R /Info {info} 0 R >>\n"
            f"startxref\n{xref_at}\n%%EOF\n").encode()
    return bytes(buf)


def append_update(base: bytes, objs: dict[int, bytes], *, root: int, info: int, size: int) -> bytes:
    """Incremental update: new object versions + xref section with /Prev, appended."""
    prev = int(base.rsplit(b"startxref", 1)[1].split()[0])
    buf = bytearray(base)
    offsets = {}
    for i in sorted(objs):
        offsets[i] = len(buf)
        buf += f"{i} 0 obj\n".encode() + objs[i] + b"\nendobj\n"
    xref_at = len(buf)
    buf += _xref(offsets, full=False)
    buf += (f"trailer\n<< /Size {size} /Root {root} 0 R /Info {info} 0 R /Prev {prev} >>\n"
            f"startxref\n{xref_at}\n%%EOF\n").encode()
    return bytes(buf)


BR_PLACEHOLDER = b"/ByteRange [0 0000000000 0000000000 0000000000]"
CONTENTS_BYTES = 2048


def sign_placeholder(pdf: bytes, seed: str) -> bytes:
    """Fill /ByteRange so it covers the whole file except the /Contents hex string.
    /Contents gets deterministic filler (synthetic; no cryptography)."""
    start = pdf.index(b"/Contents <") + len(b"/Contents ")
    end = pdf.index(b">", start) + 1
    filler = (b"3082" + hashlib.sha256(seed.encode()).hexdigest().encode() * 200)[:CONTENTS_BYTES * 2]
    pdf = pdf[:start + 1] + filler + pdf[end - 1:]
    end = start + len(filler) + 2
    br = f"/ByteRange [0 {start:010d} {end:010d} {len(pdf) - end:010d}]".encode()
    assert len(br) == len(BR_PLACEHOLDER)
    return pdf.replace(BR_PLACEHOLDER, br, 1)


def signed_document(*, lines: list[str], title: str, producer: str, creator_tool: str,
                    created_pdf: str, created_xmp: str, signer: str) -> bytes:
    content = text_stream(lines)
    xmp = xmp_packet(producer, created_xmp, created_xmp, creator_tool)
    objs = {
        1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [5 0 R] /SigFlags 3 >>"
           b" /Metadata 6 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
           b" /Resources << /Font << /F1 9 0 R >> >> /Annots [5 0 R] >>",
        4: stream_obj(content),
        5: b"<< /Type /Annot /Subtype /Widget /FT /Sig /T (Signature1) /Rect [0 0 0 0]"
           b" /P 3 0 R /V 7 0 R /F 132 >>",
        6: stream_obj(xmp, "/Type /Metadata /Subtype /XML "),
        7: (b"<< /Type /Sig /Filter /Adobe.PPKLite /SubFilter /adbe.pkcs7.detached "
            + BR_PLACEHOLDER + b" /Contents <" + b"0" * (CONTENTS_BYTES * 2) + b">"
            + f" /M ({created_pdf}) /Name ({_esc(signer)}) /Reason (Investor agreement) >>".encode()),
        8: (f"<< /Title ({_esc(title)}) /Producer ({_esc(producer)}) /Creator ({_esc(creator_tool)})"
            f" /CreationDate ({created_pdf}) /ModDate ({created_pdf}) >>").encode(),
        9: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    return sign_placeholder(build(objs, root=1, info=8), seed=title + created_pdf)


def edit_after_signing(signed: bytes, *, lines: list[str], title: str, producer: str,
                       creator_tool: str, created_pdf: str, modified_pdf: str) -> bytes:
    """Incremental update replacing page content and DocInfo. XMP is left untouched."""
    objs = {
        4: stream_obj(text_stream(lines)),
        8: (f"<< /Title ({_esc(title)}) /Producer ({_esc(producer)}) /Creator ({_esc(creator_tool)})"
            f" /CreationDate ({created_pdf}) /ModDate ({modified_pdf}) >>").encode(),
    }
    return append_update(signed, objs, root=1, info=8, size=10)
