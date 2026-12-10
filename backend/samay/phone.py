"""Phone number normalisation: digits only, last 10 digits (Indian national significant number)."""
import re


def normalise(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    return digits[-10:] if len(digits) >= 10 else digits or None
