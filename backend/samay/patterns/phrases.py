"""PAT-PHRASE: scam-script wording (phrases.yaml) used by one sender in several messages.
PAT-TEMPLATE: the same long message sent again and again, word for word (numbers aside).

Only message and SMS text is read; bank alerts (SMS parsed as a bank transaction notice) are left
out, since their wording is the bank's own template. Matching is plain regular expressions: no
language model, nothing inferred.
"""
from __future__ import annotations

import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import yaml

from samay.patterns.common import register_rule, store_pattern, thresholds, tz_name, when


@lru_cache(maxsize=1)
def categories() -> dict:
    raw = yaml.safe_load(Path(__file__).with_name("phrases.yaml").read_text(encoding="utf-8"))
    return {k: (v["label"], [re.compile(p, re.I) for p in v["patterns"]]) for k, v in raw.items()}


def readable(e) -> bool:
    return e.kind in ("MESSAGE", "SMS") and bool(e.text.strip()) and not e.payload.get("bank_sms")


def matches(text: str) -> dict[str, list[str]]:
    out = {}
    for cat, (_label, pats) in categories().items():
        hits = [m.group(0) for p in pats for m in p.finditer(text)]
        if hits:
            out[cat] = hits
    return out


@register_rule
def phrases(conn, case_id, events, ids) -> int:
    t = thresholds()["phrases"]
    hits = defaultdict(list)  # (sender, category) -> [(event, matched words)]
    for e in events:
        if readable(e):
            for cat, words in matches(e.text).items():
                hits[(e.actor, cat)].append((e, words))
    n = 0
    for (sender, cat), got in sorted(hits.items(), key=lambda kv: (-len(kv[1]), kv[0][1])):
        if len(got) < t["min_messages"]:
            continue
        label = categories()[cat][0]
        quoted = sorted({w.lower() for _, ws in got for w in ws})
        store_pattern(
            conn, case_id, "PAT-PHRASE",
            f"Scam-script wording ({label}): {ids.label(sender)}, {len(got)} messages",
            (f"{ids.label(sender)} used wording from the '{label}' list in {len(got)} messages, between "
             f"{when(got[0][0].lower)} and {when(got[-1][0].upper)} ({tz_name()}). Matched: "
             + ", ".join(f"“{q}”" for q in quoted[:8]) + ". The list is in patterns/phrases.yaml; a match is "
             "wording to look at, not proof of intent."),
            [e for e, _ in got], {"sender": sender, "category": cat, "matched": quoted}, ids)
        n += 1
    return n


def _shape(text: str) -> str:
    """Text with numbers blanked and spacing/case evened out, so the same script with a new amount matches."""
    return re.sub(r"\s+", " ", re.sub(r"\d[\d,.]*", "#", text.lower())).strip()


@register_rule
def templates(conn, case_id, events, ids) -> int:
    t = thresholds()["phrases"]
    same = defaultdict(list)
    for e in events:
        if readable(e):
            s = _shape(e.text)
            if len(s.split()) >= t["template_min_words"]:
                same[s].append(e)
    n = 0
    for s, evs in same.items():
        if len(evs) < t["template_min_repeats"]:
            continue
        senders = sorted({ids.label(e.actor) for e in evs})
        store_pattern(
            conn, case_id, "PAT-TEMPLATE",
            f"Same message ×{len(evs)} from {', '.join(senders)}: “{evs[0].text.strip()[:60]}”",
            (f"This message is sent {len(evs)} times word for word (numbers aside), by {', '.join(senders)}, "
             f"between {when(evs[0].lower)} and {when(evs[-1].upper)} ({tz_name()}). Copy-paste messages suggest "
             f"a prepared script, possibly used on other victims too."),
            evs, {"shape": s, "senders": senders}, ids, severity="low")
        n += 1
    return n
