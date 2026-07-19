"""Symptom outcome mapping for structured-feature lift analysis."""

from __future__ import annotations

from typing import Any


GCC_CATEGORIES = {
    "Crash": ["ice-on-valid-code", "ice-on-invalid-code", "ice-checking", "error-recovery"],
    "Correctness": ["accepts-invalid", "rejects-valid"],
    "Miscompilation": ["wrong-code"],
    "Diagnostic": ["diagnostic", "false-negative", "false-positive", "wrong-debug", "btf-debug", "ctf-debug", "dwarf-debug"],
    "Misoptimization": ["missed-optimization", "ra", "tail-call", "code-size"],
}
LLVM_CATEGORIES = {
    "Crash": ["crash", "crash-on-valid", "crash-on-invalid", "llvm:crash", "hang", "infinite-loop", "assertion", "segfault", "llvm:hang"],
    "Correctness": ["accepts-invalid", "rejects-valid", "reject-valid", "compile-fail", "false-positive", "false-negative"],
    "Miscompilation": ["miscompilation", "wrong-code", "miscompilation:unclassified", "invalid-code-generation", "miscompilation:undef"],
    "Diagnostic": ["clang:diagnostics", "debuginfo", "wrong-debug"],
    "Misoptimization": ["missed-optimization", "slow-compile", "compile-time", "code-size", "performance"],
}


def get_keyword_category_gcc(instance: dict[str, Any]) -> str:
    values = instance.get("keywords") or []
    if not isinstance(values, list):
        values = [values]
    value_set = set(values)
    for category, markers in GCC_CATEGORIES.items():
        if any(marker in value_set for marker in markers):
            return category
    return "Uncategorized"


def get_keyword_category_llvm(instance: dict[str, Any]) -> str:
    values = instance.get("label") or []
    if not isinstance(values, list):
        values = [values]
    original = set(values)
    lowered = {value.lower() for value in values if isinstance(value, str)}
    for category, markers in LLVM_CATEGORIES.items():
        if any(marker in original or marker.lower() in lowered for marker in markers):
            return category
    return "Uncategorized"
