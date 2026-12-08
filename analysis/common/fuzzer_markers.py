"""Unified fuzzing-marker vocabulary and matching rules used by RQ2."""

from __future__ import annotations

import re


# Per-reporter sources and tracker account mappings: reporter-sources.md
IDENTITY_MARKERS = {
    "gcc": {
        "zhendong su",
        "chengnian sun",
        "qirun zhang",
        "vsevolod livinskii",
        "john regehr",
        "zdenek sojka",
    },
    "llvm": {"zhendongsu", "regehr"},
}
TOOL_MARKERS = ("csmith", "yarpgen", "randprog", "dcefuzz")
GENERIC_MARKERS = ("fuzz", "fuzzer", "fuzzing", "randomly generated")

_TOOL_RE = re.compile(r"\b(" + "|".join(re.escape(value) for value in TOOL_MARKERS) + r")\b", re.I)
_GENERIC_RE = re.compile(r"\b(" + "|".join(re.escape(value) for value in GENERIC_MARKERS) + r")\b", re.I)
_EMI_RE = re.compile(r"\bEMI\b")
_SPE_RE = re.compile(r"\bSPE\b")


def identity_marker(compiler: str, reporter: str) -> str:
    normalized = (reporter or "").strip().lower()
    return normalized if normalized in IDENTITY_MARKERS[compiler] else ""


def text_marker(text: str) -> str:
    match = _TOOL_RE.search(text or "")
    if match:
        return match.group(1).lower()
    match = _GENERIC_RE.search(text or "")
    if match:
        return match.group(1).lower()
    if _EMI_RE.search(text or ""):
        return "EMI"
    if _SPE_RE.search(text or ""):
        return "SPE"
    return ""


def match_fuzzing_markers(compiler: str, reporter: str, text: str) -> dict[str, str | bool]:
    identity = identity_marker(compiler, reporter)
    textual = text_marker(text)
    return {
        "is_fuzzer": bool(identity or textual),
        "identity_marker": identity,
        "text_marker": textual,
        "matched_source": "both" if identity and textual else "reporter" if identity else "text" if textual else "",
    }
