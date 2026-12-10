from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from typing import Any

import numpy as np

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ANALYSIS_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
PROJECT_DIR = os.path.abspath(
    os.environ.get("DECADE_BUGS_ROOT", os.path.join(ANALYSIS_DIR, ".."))
)
DATASET_DIR = os.path.join(PROJECT_DIR, "data")
DEFAULT_OUTPUT_DIR = os.path.join(PROJECT_DIR, "results", "rq4")

SPLIT_TS = 1735689600  # 2025-01-01 00:00:00 UTC

GCC_DATA_PATTERN = os.path.join(DATASET_DIR, "dataset_patch", "gcc", "*.json")
LLVM_DATA_PATTERN = os.path.join(DATASET_DIR, "dataset_patch", "llvm", "*.json")
CHANNEL_LABELS = os.path.join(DATASET_DIR, "localization_discovery_labels.json")

TEXT_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_:+.\-]*|\d+")

DIFF_MARKER_RE = re.compile(
    r"(?im)^\s*(?:diff --git\b|---\s+a/|\+\+\+\s+b/|Index:\s+\S+|@@\s)"
)
DIFF_START_RE = re.compile(
    r"^\s*(?:diff --git\b|---\s+a/|\+\+\+\s+b/|Index:\s+\S+|@@\s)"
)
DIFF_CONT_RE = re.compile(
    r"^\s*(?:index\b|new file mode\b|deleted file mode\b|similarity index\b|"
    r"rename (?:from|to)\b|---\s|\+\+\+\s|@@\s|[+\- ].*|)$"
)
TEST_PATH_RE = re.compile(
    r"""(?ix)
    \b(?:
        (?:llvm-project/)?(?:llvm|clang|flang|mlir|lld|lldb|compiler-rt|
        libcxx|libcxxabi|openmp|polly|bolt)/test
        |
        gcc(?:/gcc)?/testsuite
        |
        gcc/testsuite
        |
        (?:gcc|g\+\+|gfortran|objc|libstdc\+\+)\.[A-Za-z0-9_.+-]+
    )
    /[^\s`'"<>()\[\]{},;]+
    """
)
SUITE_TOKEN_RE = re.compile(r"\bSUITE_[A-Za-z0-9_./:-]+")

if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
if ANALYSIS_DIR not in sys.path:
    sys.path.insert(0, ANALYSIS_DIR)

from common.component_keyword_analysis import metadata_components
from common.fix_files import extract_fix_files, normalize_gcc_renames
from gcc_report_features import extract_report_features, report_features_to_text
from llvm_report_features import (
    extract_llvm_report_features,
    llvm_report_features_to_text,
)


def tokenize_text(text: str) -> list[str]:
    return [m.group(0).lower() for m in TEXT_TOKEN_RE.finditer(text or "")]


def tokenize_struct(text: str) -> list[str]:
    return [tok.lower() for tok in (text or "").split() if tok.strip()]


def read_json(path: str) -> Any:
    with open(path) as fh:
        return json.load(fh)


def write_json(path: str, obj: Any) -> None:
    with open(path, "w") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)


def remove_diff_blocks(text: str) -> tuple[str, int]:
    lines = (text or "").splitlines()
    out: list[str] = []
    in_diff = False
    dropped = 0
    for line in lines:
        stripped = line.lstrip()
        if DIFF_START_RE.match(stripped):
            in_diff = True
            dropped += 1
            continue
        if in_diff:
            if DIFF_CONT_RE.match(stripped):
                dropped += 1
                continue
            in_diff = False
        out.append(line)
    return "\n".join(out), dropped


def sanitize_report_text(text: str) -> tuple[str, dict[str, int]]:
    raw = text or ""
    had_diff = 1 if DIFF_MARKER_RE.search(raw) else 0
    had_test_path = 1 if TEST_PATH_RE.search(raw) else 0
    had_suite = 1 if SUITE_TOKEN_RE.search(raw) else 0

    clean, dropped_diff_lines = remove_diff_blocks(raw)
    clean, test_path_replacements = TEST_PATH_RE.subn(" TEST_PATH ", clean)
    clean, suite_replacements = SUITE_TOKEN_RE.subn(" SUITETOKEN ", clean)
    clean = re.sub(r"[ \t]+", " ", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean).strip()

    return clean, {
        "raw_chars": len(raw),
        "clean_chars": len(clean),
        "had_diff_marker": had_diff,
        "had_test_path": had_test_path,
        "had_suite_token": had_suite,
        "dropped_diff_lines": dropped_diff_lines,
        "test_path_replacements": test_path_replacements,
        "suite_token_replacements": suite_replacements,
        "post_diff_marker": 1 if DIFF_MARKER_RE.search(clean) else 0,
        "post_test_path": 1 if TEST_PATH_RE.search(clean) else 0,
        "post_suite_token": 1 if SUITE_TOKEN_RE.search(clean) else 0,
    }


def load_fuzzer_map(compiler: str) -> dict[str, bool]:
    return read_json(CHANNEL_LABELS)[compiler]


def gcc_struct(problem_statement: str) -> str:
    bug = {
        "problem_statement": problem_statement,
        "component": "",
        "keywords": [],
    }
    return report_features_to_text(extract_report_features(bug))


def llvm_struct(problem_statement: str, body: str) -> str:
    bug = {
        "problem_statement": problem_statement,
        "body": body,
        "labels": [],
    }
    return llvm_report_features_to_text(extract_llvm_report_features(bug))


def load_gcc_records() -> list[dict[str, Any]]:
    import glob

    fuzzer_map = load_fuzzer_map("gcc")
    records = []
    for path in sorted(glob.glob(GCC_DATA_PATTERN)):
        for offset, item in enumerate(read_json(path)):
            ps = item.get("problem_statement", "") or ""
            if len(ps) < 100:
                continue
            fix_files = extract_fix_files(
                item.get("fix_patch", ""),
                fallback_plus_header=True,
                exclude_python=False,
            )
            if not fix_files:
                continue
            created_at = item.get("created_at", 0)
            if isinstance(created_at, list):
                created_at = created_at[0] if created_at else 0
            bug_id = item.get("instance_id", "")
            records.append(
                {
                    "id": bug_id,
                    "source": os.path.relpath(path, PROJECT_DIR),
                    "offset": offset,
                    "compiler": "gcc",
                    "created_at": int(created_at or 0),
                    "query_text": ps,
                    "fix_files": fix_files,
                    "metadata_components": metadata_components(item, "gcc"),
                    "is_fuzzer": fuzzer_map[bug_id],
                }
            )
    normalize_gcc_renames(records)
    return records


def load_llvm_records() -> list[dict[str, Any]]:
    import glob

    fuzzer_map = load_fuzzer_map("llvm")
    records = []
    for path in sorted(glob.glob(LLVM_DATA_PATTERN)):
        for offset, item in enumerate(read_json(path)):
            fix_files = extract_fix_files(
                item.get("fix_patch", ""),
                fallback_plus_header=False,
                exclude_python=True,
            )
            if not fix_files:
                continue
            bug_id = item.get("instance_id", "")
            ps = item.get("problem_statement", "") or ""
            query = ps
            created_at = item.get("created_at", 0)
            if isinstance(created_at, list):
                created_at = created_at[0] if created_at else 0
            records.append(
                {
                    "id": bug_id,
                    "source": os.path.relpath(path, PROJECT_DIR),
                    "offset": offset,
                    "compiler": "llvm",
                    "created_at": int(created_at or 0),
                    "query_text": query,
                    "fix_files": fix_files,
                    "metadata_components": metadata_components(item, "llvm"),
                    "is_fuzzer": fuzzer_map[bug_id],
                }
            )
    return records


def load_records(compiler: str) -> list[dict[str, Any]]:
    if compiler == "gcc":
        return load_gcc_records()
    if compiler == "llvm":
        return load_llvm_records()
    raise ValueError(f"unknown compiler: {compiler}")


def prepare_records(
    compiler: str,
) -> tuple[list[dict[str, Any]], list[str], list[str], dict[str, Any]]:
    raw_records = load_records(compiler)
    public_records: list[dict[str, Any]] = []
    report_texts: list[str] = []
    struct_texts: list[str] = []
    totals = {
        "raw_chars": 0,
        "clean_chars": 0,
        "records_with_diff_marker": 0,
        "records_with_test_path": 0,
        "records_with_suite_token": 0,
        "post_records_with_diff_marker": 0,
        "post_records_with_test_path": 0,
        "post_records_with_suite_token": 0,
        "dropped_diff_lines": 0,
        "test_path_replacements": 0,
        "suite_token_replacements": 0,
        "struct_nonempty": 0,
    }

    for rec in raw_records:
        clean_query, stats = sanitize_report_text(rec["query_text"])
        struct_text = (
            gcc_struct(clean_query)
            if compiler == "gcc"
            else llvm_struct(clean_query, "")
        )
        report_texts.append(clean_query)
        struct_texts.append(struct_text)

        totals["raw_chars"] += stats["raw_chars"]
        totals["clean_chars"] += stats["clean_chars"]
        totals["records_with_diff_marker"] += stats["had_diff_marker"]
        totals["records_with_test_path"] += stats["had_test_path"]
        totals["records_with_suite_token"] += stats["had_suite_token"]
        totals["post_records_with_diff_marker"] += stats["post_diff_marker"]
        totals["post_records_with_test_path"] += stats["post_test_path"]
        totals["post_records_with_suite_token"] += stats["post_suite_token"]
        totals["dropped_diff_lines"] += stats["dropped_diff_lines"]
        totals["test_path_replacements"] += stats["test_path_replacements"]
        totals["suite_token_replacements"] += stats["suite_token_replacements"]
        totals["struct_nonempty"] += 1 if struct_text.strip() else 0

        public_records.append(
            {
                "id": rec["id"],
                "source": rec["source"],
                "offset": rec["offset"],
                "compiler": rec["compiler"],
                "created_at": rec["created_at"],
                "fix_files": rec["fix_files"],
                "metadata_components": rec["metadata_components"],
                "is_fuzzer": rec["is_fuzzer"],
                "query_chars_raw": stats["raw_chars"],
                "query_chars_clean": stats["clean_chars"],
                "struct_tokens": len(struct_text.split()),
                "sanitizer": {
                    "had_diff_marker": bool(stats["had_diff_marker"]),
                    "had_test_path": bool(stats["had_test_path"]),
                    "had_suite_token": bool(stats["had_suite_token"]),
                    "dropped_diff_lines": stats["dropped_diff_lines"],
                    "test_path_replacements": stats["test_path_replacements"],
                    "suite_token_replacements": stats["suite_token_replacements"],
                },
            }
        )

    train_size = sum(1 for rec in public_records if int(rec["created_at"]) < SPLIT_TS)
    totals["records"] = len(public_records)
    totals["train_size"] = train_size
    totals["test_size"] = len(public_records) - train_size
    return public_records, report_texts, struct_texts, totals


def normalize_score_rows(mat: np.ndarray) -> np.ndarray:
    mat = np.asarray(mat, dtype=np.float32)
    maxes = np.max(mat, axis=1, keepdims=True)
    maxes[maxes <= 0.0] = 1.0
    return mat / maxes


def top_indices(scores: np.ndarray, k: int) -> np.ndarray:
    if len(scores) <= k:
        return np.argsort(scores)[::-1]
    idx = np.argpartition(scores, -k)[-k:]
    return idx[np.argsort(scores[idx])[::-1]]


def positive_scores(scores: np.ndarray) -> np.ndarray:
    return np.maximum(scores, 0.0)


def build_component_prior(records: list[dict[str, Any]], train_idx: np.ndarray):
    comp_file: dict[str, Counter] = {}
    comp_count: Counter = Counter()
    for idx in train_idx:
        rec = records[int(idx)]
        for comp in rec["metadata_components"]:
            comp_count[comp] += 1
            comp_file.setdefault(comp, Counter())
            for fname in rec["fix_files"]:
                comp_file[comp][fname] += 1
    return comp_file, comp_count


def infer_component_probs(
    report_row: np.ndarray,
    records: list[dict[str, Any]],
    train_idx: np.ndarray,
    comp_count: Counter,
) -> dict[str, float]:
    # Every positive report-channel match contributes.  The BM25 score itself
    # supplies the evidence weight, so no arbitrary neighbor or component
    # cutoff is introduced at prediction time.
    idxs = np.flatnonzero(positive_scores(report_row) > 0.0)
    weights: Counter = Counter()
    pos = positive_scores(report_row)
    for local_idx in idxs:
        weight = float(pos[int(local_idx)])
        if weight > 0.0:
            rec = records[int(train_idx[int(local_idx)])]
            for comp in rec["metadata_components"]:
                weights[comp] += weight
    if not weights:
        total = sum(comp_count.values()) or 1
        return {comp: cnt / total for comp, cnt in comp_count.items()}
    total = sum(weights.values()) or 1.0
    return {comp: val / total for comp, val in weights.items()}


def build_component_evidence(
    report_scores: np.ndarray,
    records: list[dict[str, Any]],
    train_idx: np.ndarray,
) -> list[dict[str, float]]:
    """Build the file-level component channel once for a query split."""
    comp_file, comp_count = build_component_prior(records, train_idx)
    evidence: list[dict[str, float]] = []
    for report_row in report_scores:
        comp_probs = infer_component_probs(report_row, records, train_idx, comp_count)
        file_scores: dict[str, float] = {}
        for comp, prob in comp_probs.items():
            freq = comp_file.get(comp)
            if not freq:
                continue
            total = sum(freq.values())
            if total <= 0:
                continue
            for fname, count in freq.items():
                file_scores[fname] = file_scores.get(fname, 0.0) + prob * (
                    count / total
                )
        evidence.append(file_scores)
    return evidence


def prepare_compiler(compiler: str) -> dict[str, Any]:
    records, report_texts, struct_texts, _ = prepare_records(compiler)
    for rec, q, s in zip(records, report_texts, struct_texts):
        rec["query_text"] = q
        rec["struct_text"] = s
    report_tokens = [tokenize_text(t) for t in report_texts]
    struct_tokens = [tokenize_struct(t) for t in struct_texts]
    has_struct = np.asarray([bool(toks) for toks in struct_tokens])
    return {
        "records": records,
        "report_tokens": report_tokens,
        "struct_tokens": struct_tokens,
        "has_struct": has_struct,
    }
