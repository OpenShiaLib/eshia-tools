#!/usr/bin/env python3
"""Shared AI client for the Eshia translation pipeline.

Talks to the local OpenCode service (handles auth for us) via
POST /api/experimental/generate/text. No Google Translate, no raw API keys.

Model choice matters for this corpus: classical Arabic / Persian hadith and
fiqh prose needs a model that keeps literary register and technical terms.
Defaults are tuned for that; override per call with --model.
"""
from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass

# path to the opencode CLI of the running desktop service
OC_CLI = ("/home/seyal/.config/ai.opencode.desktop/cli/2.4.4-x64/opencode-cli")

# Models validated for literary Arabic/Persian -> target translation.
#   qwen3.8-flash : chosen default — strong literary register for this corpus
#   mimo/glm      : fallbacks when a model is unavailable or rate-limited
DEFAULT_MODEL = ("opencode-go", "qwen3.8-flash")
STRONG_MODEL = ("opencode-go", "qwen3.8-flash")
FALLBACK_MODELS = [
    ("opencode-go", "qwen3.8-flash"),
    ("opencode-go", "mimo-v2.6-flash"),
    ("opencode-go", "qwen3.7-plus"),
    ("opencode-go", "glm-5.3-flash"),
    ("opencode-go", "minimax-m3"),
    ("opencode-go", "deepseek-v4.1-flash"),
]


class AIError(RuntimeError):
    pass


@dataclass
class AIResult:
    text: str
    model: str
    attempts: int


def _call(prompt: str, provider: str, model: str, timeout: int = 600) -> str:
    body = json.dumps({
        "prompt": prompt,
        "model": {"providerID": provider, "id": model},
    })
    proc = subprocess.run(
        [OC_CLI, "api", "post", "/api/experimental/generate/text",
         "--data", body],
        capture_output=True, text=True, timeout=timeout,
    )
    out = (proc.stdout or "").strip() or (proc.stderr or "").strip()
    if not out:
        raise AIError(f"empty response from {provider}/{model}")
    try:
        data = json.loads(out)
    except json.JSONDecodeError as exc:
        raise AIError(f"non-JSON response from {provider}/{model}: "
                      f"{out[:300]}") from exc

    if "data" in data and isinstance(data["data"], dict):
        text = data["data"].get("text")
        if text is None:
            raise AIError(f"no text in response: {json.dumps(data)[:300]}")
        return text

    # error shapes
    tag = data.get("_tag", "Error")
    msg = data.get("message", out[:300])
    reason = data.get("reason", "")
    if reason in ("rate_limit",) or "limit" in str(msg).lower():
        raise AIError(f"RATE_LIMIT: {msg}")
    raise AIError(f"{tag}: {msg}")


def generate(prompt: str,
             model: tuple[str, str] | None = None,
             retries: int = 4,
             verbose: bool = False,
             strict: bool = False) -> AIResult:
    """Call the model, retrying on transient failures across fallbacks.

    `strict=True` keeps the run on the requested model only: it still retries
    transient failures (rate limits, timeouts, blank completions) but never
    silently substitutes another model. Use it when the model itself was a
    measured choice — falling back would hand back output from a model that
    was never evaluated.
    """
    primary = model or DEFAULT_MODEL
    chain = [primary] + ([] if strict else
                         [m for m in FALLBACK_MODELS if m != primary])
    last_err: Exception | None = None

    for attempt in range(1, retries + 1):
        for provider, mid in chain:
            try:
                text = _call(prompt, provider, mid)
                if not text.strip():
                    raise AIError("blank completion")
                if verbose:
                    print(f"  [ai] {provider}/{mid} ok "
                          f"({len(text)} chars, attempt {attempt})")
                return AIResult(text=text, model=f"{provider}/{mid}",
                                attempts=attempt)
            except AIError as exc:
                last_err = exc
                if str(exc).startswith("RATE_LIMIT"):
                    if verbose:
                        print(f"  [ai] rate limited on {mid}, backoff "
                              f"{60 * attempt}s")
                    time.sleep(60 * attempt)
                    break  # restart chain after backoff
                if verbose:
                    print(f"  [ai] {mid} failed: {str(exc)[:120]}")
                if strict:
                    # stay on this model: wait out the failure and retry it
                    time.sleep(15 * attempt)
                    break
                continue
            except subprocess.TimeoutExpired:
                last_err = AIError(f"timeout on {provider}/{mid}")
                if strict:
                    time.sleep(15 * attempt)
                continue

    raise AIError(f"all models failed after {retries} rounds: {last_err}")


# ---------------------------------------------------------------- prompts

SYSTEM_STYLE_EN = """You are a senior translator of classical Islamic scholarship \
(Shi'i hadith, fiqh and kalaam prose) from Arabic/Persian into {target}.

HARD RULES
1. Translate EVERY segment you are given. Never skip, summarise, or omit.
2. Preserve the literary and scholastic register. Do not modernise, simplify, \
or "improve" the argument.
3. Use the supplied GLOSSARY exactly as given for any term it lists. \
The glossary is authoritative — deviation is a defect.
4. Keep proper names, isnad chains (hadith transmission chains) and Qur'an \
citations recognisable. Transliterate names using the glossary's form if given.
5. Keep every number, page marker, footnote reference like (1), and hadith \
numbering exactly as in the source.
6. Do not add commentary, footnotes, warnings, or your own opinions.
7. Output ONLY the JSON asked for. No prose around it.
"""


def build_glossary_block(glossary_entries: list[dict]) -> str:
    """Render glossary entries into a prompt section."""
    if not glossary_entries:
        return "(no glossary terms apply to this segment)"
    lines = []
    for e in glossary_entries:
        src = e.get("source", "")
        tgt = e.get("render", "")
        note = e.get("note", "")
        line = f"- {src}  ->  {tgt}"
        if note:
            line += f"   [{note}]"
        lines.append(line)
    return "\n".join(lines)
