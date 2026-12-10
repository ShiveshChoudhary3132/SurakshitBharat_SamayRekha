"""IMEI check digit (Luhn, as specified for the IMEI in 3GPP TS 23.003).

A wrong check digit proves only that the 15 digits as written are not a valid IMEI. It does
not say which digit is wrong. When swapping one adjacent pair gives a valid number, those
numbers are listed as candidates for a person to compare with the handset (*#06# or the
label under the battery); none of them is chosen.
"""
from __future__ import annotations


def luhn_ok(digits: str) -> bool:
    if not digits.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            d -= 9 if d > 9 else 0
        total += d
    return total % 10 == 0


DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def normalise(text: str) -> str | None:
    """15 digits after dropping spaces and writing Devanagari digits (०-९) as ASCII, else None.
    Nothing else is altered: an O is never read as 0, an l never as 1."""
    d = text.replace(" ", "").translate(DEVANAGARI_DIGITS)
    return d if len(d) == 15 and d.isdigit() else None


def swap_candidates(imei: str) -> list[str]:
    """Valid IMEIs that differ from `imei` by one swap of two adjacent, different digits."""
    out = []
    for i in range(len(imei) - 1):
        if imei[i] == imei[i + 1]:
            continue
        c = imei[:i] + imei[i + 1] + imei[i] + imei[i + 2:]
        if luhn_ok(c):
            out.append(c)
    return out


def check(imei: str) -> dict:
    ok = luhn_ok(imei)
    return {"imei": imei, "check_digit_ok": ok, "tac": imei[:8],
            "swap_candidates": [] if ok else swap_candidates(imei)}
