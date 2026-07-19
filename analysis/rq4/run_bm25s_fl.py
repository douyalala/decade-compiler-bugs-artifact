#!/usr/bin/env python3
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import re
import sys
import time
from collections import Counter
from typing import Any

import bm25s
import numpy as np


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ANALYSIS_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
PROJECT_DIR = os.path.abspath(
    os.environ.get("DECADE_BUGS_ROOT", os.path.join(ANALYSIS_DIR, ".."))
)
DATASET_DIR = os.path.join(PROJECT_DIR, "data")
DEFAULT_OUTPUT_DIR = os.path.join(PROJECT_DIR, "results", "rq4")

SPLIT_TS = 1735689600      # 2025-01-01 00:00:00 UTC
VAL_SPLIT_TS = 1704067200  # 2024-01-01 00:00:00 UTC

GCC_DATA_PATTERN = os.path.join(DATASET_DIR, "dataset_patch", "gcc", "*.json")
LLVM_DATA_PATTERN = os.path.join(DATASET_DIR, "dataset_patch", "llvm", "*.json")
FUZZER_PATCH_PATH = os.path.join(
    PROJECT_DIR, "results", "rq2", "fuzzer_user_classification_patch.json"
)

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

from gcc_report_features import extract_report_features, report_features_to_text  # noqa: E402
from llvm_report_features import (  # noqa: E402
    extract_llvm_report_features,
    llvm_report_features_to_text,
)
from common.component_keyword_analysis import metadata_components  # noqa: E402
from common.fix_files import extract_fix_files, normalize_gcc_renames  # noqa: E402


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
    if not os.path.exists(FUZZER_PATCH_PATH):
        return {}
    data = read_json(FUZZER_PATCH_PATH)
    key = "GCC" if compiler == "gcc" else "LLVM"
    return {row["instance_id"]: bool(row.get("is_fuzzer")) for row in data.get(key, [])}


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
        for item in read_json(path):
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
                    "compiler": "gcc",
                    "created_at": int(created_at or 0),
                    "query_text": ps,
                    "fix_files": fix_files,
                    "metadata_components": metadata_components(item, "gcc"),
                    "is_fuzzer": fuzzer_map.get(bug_id, False),
                }
            )
    normalize_gcc_renames(records)
    return records


def load_llvm_records() -> list[dict[str, Any]]:
    import glob

    fuzzer_map = load_fuzzer_map("llvm")
    records = []
    for path in sorted(glob.glob(LLVM_DATA_PATTERN)):
        for item in read_json(path):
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
                    "compiler": "llvm",
                    "created_at": int(created_at or 0),
                    "query_text": query,
                    "fix_files": fix_files,
                    "metadata_components": metadata_components(item, "llvm"),
                    "is_fuzzer": fuzzer_map.get(bug_id, False),
                }
            )
    return records


def load_records(compiler: str) -> list[dict[str, Any]]:
    if compiler == "gcc":
        return load_gcc_records()
    if compiler == "llvm":
        return load_llvm_records()
    raise ValueError(f"unknown compiler: {compiler}")


def prepare_records(compiler: str) -> tuple[list[dict[str, Any]], list[str], list[str], dict[str, Any]]:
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
        struct_text = gcc_struct(clean_query) if compiler == "gcc" else llvm_struct(clean_query, "")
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


class BM25sChannel:
    def __init__(self, docs_tokens: list[list[str]], n_threads: int):
        self.n_docs = len(docs_tokens)
        self.n_threads = n_threads
        self.model = bm25s.BM25()
        self.model.index(docs_tokens, show_progress=False)

    def all_scores(self, query_tokens: list[list[str]]) -> np.ndarray:
        if not query_tokens:
            return np.zeros((0, self.n_docs), dtype=np.float32)
        results = self.model.retrieve(
            query_tokens,
            k=self.n_docs,
            sorted=True,
            show_progress=False,
            n_threads=self.n_threads,
            chunksize=64,
        )
        docs = np.asarray(results.documents)
        scores = np.asarray(results.scores, dtype=np.float32)
        out = np.zeros((docs.shape[0], self.n_docs), dtype=np.float32)
        rows = np.arange(docs.shape[0])[:, None]
        out[rows, docs] = scores
        return out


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
                file_scores[fname] = file_scores.get(fname, 0.0) + prob * (count / total)
        evidence.append(file_scores)
    return evidence


def rank_files(
    sim_row: np.ndarray,
    records: list[dict[str, Any]],
    train_idx: np.ndarray,
    top_neighbors: int,
    prior_weight: float,
    component_scores: dict[str, float] | None = None,
) -> list[str]:
    retrieval_scores: dict[str, float] = {}
    pos = positive_scores(sim_row)
    for local_idx in top_indices(sim_row, min(top_neighbors, len(sim_row))):
        weight = float(pos[int(local_idx)])
        rec = records[int(train_idx[int(local_idx)])]
        for fname in rec["fix_files"]:
            retrieval_scores[fname] = retrieval_scores.get(fname, 0.0) + weight

    # Normalize the two file-level evidence channels separately.  This keeps
    retrieval_max = max(retrieval_scores.values(), default=0.0)
    component_scores = component_scores or {}
    component_max = max(component_scores.values(), default=0.0)
    candidates = set(retrieval_scores) | set(component_scores)
    ranked_scores = {}
    for fname in candidates:
        retrieval = retrieval_scores.get(fname, 0.0) / retrieval_max if retrieval_max > 0.0 else 0.0
        component = component_scores.get(fname, 0.0) / component_max if component_max > 0.0 else 0.0
        ranked_scores[fname] = (retrieval + prior_weight * component) / (1.0 + prior_weight)
    return [fname for fname, _ in sorted(ranked_scores.items(), key=lambda item: (-item[1], item[0]))]


def run_config(
    records: list[dict[str, Any]],
    train_idx: np.ndarray,
    query_idx: np.ndarray,
    report_sim_raw: np.ndarray,
    struct_sim_raw: np.ndarray,
    has_struct_query: np.ndarray,
    struct_weight: float,
    use_prior: bool,
    prior_weight: float,
    top_neighbors: int,
    component_evidence: list[dict[str, float]] | None = None,
) -> dict[str, Any]:
    report_norm = normalize_score_rows(report_sim_raw)
    if struct_weight > 0.0:
        struct_norm = normalize_score_rows(struct_sim_raw)
        sim = (report_norm + struct_weight * struct_norm) / (1.0 + struct_weight)
        sim = sim.copy()
        sim[~has_struct_query] = report_norm[~has_struct_query]
    else:
        sim = report_norm

    hits = {1: [], 5: [], 10: []}
    groups = {
        "fuzzer-found": {1: [], 5: [], 10: []},
        "non-fuzzer-marked": {1: [], 5: [], 10: []},
    }
    hit5 = []
    for row_i, idx in enumerate(query_idx):
        ranked = rank_files(
            sim[row_i],
            records,
            train_idx,
            top_neighbors,
            prior_weight,
            component_evidence[row_i] if use_prior and component_evidence is not None else None,
        )
        truth = set(records[int(idx)]["fix_files"])
        group = "fuzzer-found" if records[int(idx)]["is_fuzzer"] else "non-fuzzer-marked"
        for k in (1, 5, 10):
            hit = 1 if truth & set(ranked[:k]) else 0
            hits[k].append(hit)
            groups[group][k].append(hit)
        hit5.append(hits[5][-1])
    return {
        "metrics": {f"File@{k}": float(np.mean(hits[k])) for k in (1, 5, 10)},
        "fuzzer_user": {
            group: {
                "count": len(vals[1]),
                **{f"File@{k}": float(np.mean(vals[k])) if vals[k] else 0.0 for k in (1, 5, 10)},
            }
            for group, vals in groups.items()
        },
        "hit5": hit5,
    }


def mcnemar(a: list[int], b: list[int]) -> dict[str, float | int]:
    arr_a = np.asarray(a, dtype=bool)
    arr_b = np.asarray(b, dtype=bool)
    n01 = int(np.sum(~arr_a & arr_b))
    n10 = int(np.sum(arr_a & ~arr_b))
    n = n01 + n10
    if n == 0:
        p = 1.0
    else:
        k = min(n01, n10)
        if n < 1000:
            p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n))
        else:
            z = (abs(n01 - n10) - 1) / math.sqrt(n)
            p = math.erfc(z / math.sqrt(2))
    return {"better": n01, "worse": n10, "p": p}


def prepare_compiler(compiler: str, n_threads: int) -> dict[str, Any]:
    records, report_texts, struct_texts, sanitizer_stats = prepare_records(compiler)
    for rec, q, s in zip(records, report_texts, struct_texts):
        rec["query_text"] = q
        rec["struct_text"] = s
    train_idx = np.asarray([i for i, r in enumerate(records) if int(r["created_at"]) < SPLIT_TS], dtype=int)
    test_idx = np.asarray([i for i, r in enumerate(records) if int(r["created_at"]) >= SPLIT_TS], dtype=int)
    core_idx = np.asarray([i for i in train_idx if int(records[int(i)]["created_at"]) < VAL_SPLIT_TS], dtype=int)
    valid_idx = np.asarray([i for i in train_idx if VAL_SPLIT_TS <= int(records[int(i)]["created_at"]) < SPLIT_TS], dtype=int)
    report_tokens = [tokenize_text(t) for t in report_texts]
    struct_tokens = [tokenize_struct(t) for t in struct_texts]
    has_struct = np.asarray([bool(toks) for toks in struct_tokens])
    return {
        "records": records,
        "report_tokens": report_tokens,
        "struct_tokens": struct_tokens,
        "has_struct": has_struct,
        "train_idx": train_idx,
        "test_idx": test_idx,
        "core_idx": core_idx,
        "valid_idx": valid_idx,
        "sanitizer_stats": sanitizer_stats,
        "n_threads": n_threads,
    }


def score_split(data: dict[str, Any], train_idx: np.ndarray, query_idx: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    t0 = time.time()
    report_index = BM25sChannel([data["report_tokens"][int(i)] for i in train_idx], data["n_threads"])
    struct_index = BM25sChannel([data["struct_tokens"][int(i)] for i in train_idx], data["n_threads"])
    report_scores = report_index.all_scores([data["report_tokens"][int(i)] for i in query_idx])
    struct_scores = struct_index.all_scores([data["struct_tokens"][int(i)] for i in query_idx])
    print(
        f"    scored train={len(train_idx)} query={len(query_idx)} "
        f"in {time.time() - t0:.1f}s",
        flush=True,
    )
    return report_scores, struct_scores


def select_global_weights(
    compilers: dict[str, dict[str, Any]],
    struct_grid: list[float],
    prior_grid: list[float],
    top_neighbors: int,
) -> dict[str, Any]:
    best = None
    trials = []
    validation_cache = {}
    for compiler, data in compilers.items():
        print(f"[{compiler}] validation scoring", flush=True)
        report_scores, struct_scores = score_split(data, data["core_idx"], data["valid_idx"])
        print(f"[{compiler}] building validation component evidence", flush=True)
        component_evidence = build_component_evidence(
            report_scores, data["records"], data["core_idx"]
        )
        validation_cache[compiler] = (report_scores, struct_scores, component_evidence)
    for alpha in struct_grid:
        for beta in prior_grid:
            vals = []
            per_compiler = {}
            for compiler, data in compilers.items():
                report_scores, struct_scores, component_evidence = validation_cache[compiler]
                result = run_config(
                    data["records"],
                    data["core_idx"],
                    data["valid_idx"],
                    report_scores,
                    struct_scores,
                    data["has_struct"][data["valid_idx"]],
                    alpha,
                    True,
                    beta,
                    top_neighbors,
                    component_evidence,
                )
                f5 = result["metrics"]["File@5"]
                vals.append(f5)
                per_compiler[compiler] = result["metrics"]
            macro = float(np.mean(vals))
            trial = {
                "alpha": alpha,
                "beta": beta,
                "macro_File@5": macro,
                "per_compiler": per_compiler,
            }
            trials.append(trial)
            if (
                best is None
                or macro > best["macro_File@5"]
                or (
                    macro == best["macro_File@5"]
                    and (alpha, beta) < (best["alpha"], best["beta"])
                )
            ):
                best = trial
            print(f"  alpha={alpha} beta={beta} macro_valid_File@5={macro:.4f}", flush=True)
    assert best is not None
    return {"selected": best, "trials": trials}


def evaluate_compiler(
    data: dict[str, Any],
    alpha: float,
    beta: float,
    top_neighbors: int,
) -> dict[str, Any]:
    print("  test scoring", flush=True)
    report_scores, struct_scores = score_split(data, data["train_idx"], data["test_idx"])
    print("  building test component evidence", flush=True)
    component_evidence = build_component_evidence(
        report_scores, data["records"], data["train_idx"]
    )
    configs = {
        "BM25s": {"alpha": 0.0, "prior": False, "beta": 0.0},
        "BM25s+Struct": {"alpha": alpha, "prior": False, "beta": 0.0},
        "BM25s+Prior": {"alpha": 0.0, "prior": True, "beta": beta},
        "BM25s+Struct+Prior": {"alpha": alpha, "prior": True, "beta": beta},
    }
    experiments = {}
    for label, cfg in configs.items():
        result = run_config(
            data["records"],
            data["train_idx"],
            data["test_idx"],
            report_scores,
            struct_scores,
            data["has_struct"][data["test_idx"]],
            cfg["alpha"],
            cfg["prior"],
            cfg["beta"],
            top_neighbors,
            component_evidence,
        )
        experiments[label] = result
        m = result["metrics"]
        print(f"    {label}: F@1={m['File@1']:.3f} F@5={m['File@5']:.3f} F@10={m['File@10']:.3f}", flush=True)
    base = experiments["BM25s"]["hit5"]
    significance = {}
    for label in ("BM25s+Struct", "BM25s+Prior", "BM25s+Struct+Prior"):
        sig = mcnemar(base, experiments[label]["hit5"])
        sig["delta_pp"] = (
            experiments[label]["metrics"]["File@5"] - experiments["BM25s"]["metrics"]["File@5"]
        ) * 100
        significance[f"{label} vs BM25s"] = sig
    sig = mcnemar(experiments["BM25s+Prior"]["hit5"], experiments["BM25s+Struct+Prior"]["hit5"])
    sig["delta_pp"] = (
        experiments["BM25s+Struct+Prior"]["metrics"]["File@5"]
        - experiments["BM25s+Prior"]["metrics"]["File@5"]
    ) * 100
    significance["Full vs Component/File"] = sig
    for result in experiments.values():
        result.pop("hit5", None)
    return {"experiments": experiments, "significance": significance}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run strict leakage-free BM25s file-localization experiments."
    )
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--n-threads", type=int, default=8)
    parser.add_argument("--compiler", choices=["gcc", "llvm", "all"], default="all")
    parser.add_argument(
        "--struct-grid",
        type=float,
        nargs="+",
        default=[0.25, 0.5, 1.0, 1.5, 2.0, 3.0],
    )
    parser.add_argument(
        "--prior-grid",
        type=float,
        nargs="+",
        default=[0.05, 0.1, 0.25, 0.5, 1.0, 2.0],
    )
    parser.add_argument("--top-neighbors", type=int, default=10)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    os.makedirs(args.output_dir, exist_ok=True)
    compilers = ["gcc", "llvm"] if args.compiler == "all" else [args.compiler]
    t0 = time.time()
    prepared = {}
    for compiler in compilers:
        print(f"[{compiler}] preparing strict sanitized records", flush=True)
        prepared[compiler] = prepare_compiler(compiler, args.n_threads)
        data = prepared[compiler]
        print(
            f"[{compiler}] total={len(data['records'])} core={len(data['core_idx'])} "
            f"valid={len(data['valid_idx'])} train={len(data['train_idx'])} test={len(data['test_idx'])}",
            flush=True,
        )
    tuning = select_global_weights(
        prepared,
        args.struct_grid,
        args.prior_grid,
        args.top_neighbors,
    )
    alpha = tuning["selected"]["alpha"]
    beta = tuning["selected"]["beta"]
    print(f"[global] selected alpha={alpha} beta={beta}", flush=True)
    results = {
        "protocol": "strict leakage-free BM25s report/fingerprint retrieval with file-level component fusion",
        "params": {
            "temporal_test_split": "created_at >= 2025-01-01",
            "validation_split": "2024-01-01 <= created_at < 2025-01-01 inside the training pool",
            "top_neighbors": args.top_neighbors,
            "component_inference": "all positive report scores over training metadata assignments",
            "component_file_distribution": "all eligible training fix files conditioned on metadata assignments",
            "multi_component_unit": "one (bug, metadata-component) assignment",
            "struct_grid": args.struct_grid,
            "prior_grid": args.prior_grid,
        },
        "leakage_guard": {
            "gcc_query_fields": ["problem_statement_after_strict_sanitization"],
            "llvm_query_fields": [
                "problem_statement_after_strict_sanitization",
                "initial_issue_body_after_strict_sanitization",
            ],
            "forbidden_query_fields": [
                "test_patch",
                "test_path",
                "fix_patch",
                "fix_files",
                "keywords",
                "labels",
                "priority",
                "tracker_component",
            ],
            "sanitizer_removed": [
                "unified_diff_blocks",
                "repo_test_paths",
                "SUITE_path_tokens",
            ],
            "component_prior": (
                "Component probabilities use all positive report-channel BM25 "
                "scores and the metadata components of matched training bugs. "
                "Component-to-file frequencies use their eligible fix files. "
                "Multiple LLVM components remain separate assignments, and the "
                "held-out query bug's component metadata is never read."
            ),
            "report_struct": (
                "Structured tokens are extracted from sanitized report text with "
                "empty component, keywords, and labels."
            ),
        },
        "tuning": tuning,
        "compilers": {},
    }
    for compiler, data in prepared.items():
        print(f"[{compiler}] evaluating test split", flush=True)
        comp_result = evaluate_compiler(
            data,
            alpha,
            beta,
            args.top_neighbors,
        )
        comp_result["data"] = {
            "total": len(data["records"]),
            "core_train": len(data["core_idx"]),
            "validation": len(data["valid_idx"]),
            "train": len(data["train_idx"]),
            "test": len(data["test_idx"]),
            "struct_nonempty_train": int(data["has_struct"][data["train_idx"]].sum()),
            "struct_nonempty_test": int(data["has_struct"][data["test_idx"]].sum()),
            "fuzzer_train": int(sum(data["records"][int(i)]["is_fuzzer"] for i in data["train_idx"])),
            "fuzzer_test": int(sum(data["records"][int(i)]["is_fuzzer"] for i in data["test_idx"])),
            "component_labeled_train": int(sum(bool(data["records"][int(i)]["metadata_components"]) for i in data["train_idx"])),
            "component_labeled_test": int(sum(bool(data["records"][int(i)]["metadata_components"]) for i in data["test_idx"])),
            "sanitizer": data["sanitizer_stats"],
        }
        results["compilers"][compiler] = comp_result
    elapsed = time.time() - t0
    out_path = os.path.join(args.output_dir, "bm25s_results.json")
    write_json(out_path, results)
    print(f"saved {out_path}")
    print(f"elapsed {elapsed:.1f}s")


if __name__ == "__main__":
    main()
