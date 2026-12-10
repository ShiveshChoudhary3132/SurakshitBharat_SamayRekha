"""How strongly a finding may be worded, and words it must not use.

Every finding is an investigative lead, never an evaluative opinion: the tool does not weigh two
competing propositions, so it never says "supports" or gives a likelihood ratio (ENFSI Guideline
for Evaluative Reporting 2015; UK FSR guidance on expressing conclusions, which also warns that
"consistent with" says nothing unless the alternative is ruled out). For the strength of each
status it uses the vocabulary of Casey's certainty scale (Casey 2002, "Error, uncertainty and
loss in digital evidence", IJDE 1(2)), capped well below its top: an automated structural check
never claims more than "probable".

  CONFLICT           C1  the record as printed is contradicted by other evidence in the case
  REVIEW             C3  possible; a person has to check it against the original
  INSUFFICIENT_DATA  --  not graded: nothing to test it against
  HIGH               C4  probable, on the structural checks run; not a finding about the content

An evaluative opinion needs two propositions and a qualified person; that is for the signatory.
"""
from __future__ import annotations

import re

STRENGTH = {
    "CONFLICT": {"scale": "C1", "words": "contradicted: the record as printed disagrees with other evidence in this case"},
    "REVIEW": {"scale": "C3", "words": "possible: a lead for a person to check against the original"},
    "INSUFFICIENT_DATA": {"scale": None, "words": "not graded: nothing to test it against"},
    "HIGH": {"scale": "C4", "words": "probable, on the structural checks run; says nothing about the content"},
}
SCALE_NOTE = ("Strength uses the vocabulary of Casey's certainty scale (C0 to C6), capped at C4: an automated "
              "check is never 'almost certain'. These are investigative leads, not evaluative opinions.")

# Over-claiming words. A negation right before them ("not proof", "cannot show it is authentic") is fine.
_STRONG = r"prove[sd]?|proof|conclusive(?:ly)?|definitely|undoubtedly|beyond (?:reasonable )?doubt|" \
          r"genuine|authentic|forged|fake|fraudulent|guilty|tampered"
FORBIDDEN = re.compile(rf"\b(?:{_STRONG})\b|\bconsistent with\b", re.I)
_NEGATED = re.compile(r"\b(?:not|no|never|cannot|nor|without)\s+(?:\w+\s+){0,5}$", re.I)


def strength(status: str) -> dict:
    return STRENGTH.get(status, {"scale": None, "words": "not graded"})


def lint(text: str) -> list[str]:
    """Phrases in `text` that claim more than a lead can; empty when the wording is fine."""
    out = []
    for m in FORBIDDEN.finditer(text or ""):
        if m.group(0).lower() == "consistent with" or not _NEGATED.search(text[:m.start()]):
            out.append(text[max(0, m.start() - 30):m.end() + 20])
    return out
