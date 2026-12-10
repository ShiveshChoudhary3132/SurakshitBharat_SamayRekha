"""Optional local LLM (Ollama) for reading descriptive fields off OCR'd seizure-memo text.

Off unless SR_LLM=1. Talks only to the Ollama server on this machine (127.0.0.1:11434 or
SR_OLLAMA_URL, which must be a loopback address). Model: SR_MODEL, default
qwen2.5:7b-instruct-q4_K_M; qwen2.5:3b-instruct-q4_K_M is the smaller fallback.
temperature 0, fixed seed, output constrained to a JSON schema.

The model only *copies* text. Every value it returns is accepted only if it occurs literally in
the OCR text; anything else is discarded and the field reported CANNOT-DETERMINE. It never
decides anything: no finding, check or verdict reads its output.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlparse

DEFAULT_MODEL = "qwen2.5:7b-instruct-q4_K_M"
FALLBACK_MODEL = "qwen2.5:3b-instruct-q4_K_M"
FIELDS = {
    "handset_make_model": "make and model of the mobile handset, as written",
    "handset_colour": "colour of the handset, as written",
    "seized_from": "name of the person the articles were seized from, as written",
    "place_of_seizure": "place of seizure, as written",
    "seizing_officer": "name and rank of the seizing officer, as written",
    "witnesses": "names of the witnesses, as written",
}
CD = "CANNOT-DETERMINE"
PROMPT = ("Copy fields from this seizure memo text. Copy characters exactly as they appear, "
          "including any OCR mistakes. Do not correct, translate, complete or infer. "
          "If a field is not written in the text, return an empty string.\n\nFields:\n{fields}\n\n"
          "Text:\n<<<\n{text}\n>>>")


def enabled() -> bool:
    return os.environ.get("SR_LLM", "0") == "1"


def model() -> str:
    return os.environ.get("SR_MODEL", DEFAULT_MODEL)


def _url() -> str:
    url = os.environ.get("SR_OLLAMA_URL", "http://127.0.0.1:11434")
    if urlparse(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("SR_OLLAMA_URL must point at this machine; no remote model is ever used")
    return url.rstrip("/")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        raise urllib.error.HTTPError(req.full_url, code, f"redirect to {newurl} refused", headers, fp)


# The plain urlopen() would send the memo text through any HTTP(S)_PROXY in the environment, even
# for 127.0.0.1, and would follow a redirect off the machine. Neither is allowed here.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def schema() -> dict:
    return {"type": "object", "properties": {k: {"type": "string"} for k in FIELDS},
            "required": list(FIELDS)}


def ask(text: str, timeout: float = 600) -> tuple[dict | None, str | None]:
    """Raw model output (unverified), or (None, reason) when the model is unavailable."""
    body = json.dumps({
        "model": model(), "stream": False, "format": schema(),
        "options": {"temperature": 0, "seed": 0},
        "prompt": PROMPT.format(fields="\n".join(f"- {k}: {v}" for k, v in FIELDS.items()), text=text),
    }).encode()
    req = urllib.request.Request(f"{_url()}/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with _OPENER.open(req, timeout=timeout) as r:  # noqa: S310 - loopback only, no proxy, no redirect
            out = json.loads(r.read().decode("utf-8"))
        return json.loads(out["response"]), None
    except urllib.error.HTTPError as e:
        return None, f"Ollama answered {e.code} (is the model '{model()}' pulled?)"
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return None, f"Ollama not reachable ({getattr(e, 'reason', e)})"
    except (KeyError, ValueError) as e:
        return None, f"unusable model output ({e})"


def verify(raw: dict | None, text: str) -> dict[str, dict]:
    """Keep a value only if it is a literal substring of the OCR text."""
    out = {}
    for k in FIELDS:
        v = (raw or {}).get(k)
        if isinstance(v, str) and v.strip() and v.strip() in text:
            out[k] = {"value": v.strip(), "status": "VERIFIED_LITERAL"}
        elif isinstance(v, str) and v.strip():
            out[k] = {"value": None, "status": CD, "discarded": v,
                      "why": "model output is not a literal substring of the memo text; discarded"}
        else:
            out[k] = {"value": None, "status": CD, "why": "not returned"}
    return out


def extract(text: str) -> dict:
    """{'used': bool, 'model': str|None, 'problem': str|None, 'fields': {...}}"""
    if not enabled():
        return {"used": False, "model": None, "problem": "LLM off (set SR_LLM=1 to use a local Ollama model)",
                "fields": {k: {"value": None, "status": CD, "why": "LLM off"} for k in FIELDS}}
    raw, problem = ask(text)
    if raw is None:
        return {"used": False, "model": model(), "problem": problem,
                "fields": {k: {"value": None, "status": CD, "why": problem} for k in FIELDS}}
    return {"used": True, "model": model(), "problem": None, "fields": verify(raw, text)}
