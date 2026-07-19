#!/usr/bin/env python3
"""Reproduce the RQ4 T2--T4 total-resolution-lifetime slices.

The primary RQ4 experiment validates on 2024 and tests on 2025.  This
analysis shifts the temporal boundary back by one year, validates on 2023,
trains the final indexes on bugs created before 2024, and evaluates 2024--2025
bugs.  Short/long strata use each compiler's training-pool median T2--T4.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Callable

import numpy as np


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import run_bm25s_fl as bm  # noqa: E402


SOURCE_TIMEZONE = dt.timezone(dt.timedelta(hours=8))
ALPHA_GRID = [0.25, 0.5, 1.0, 1.5, 2.0, 3.0]
BETA_GRID = [0.05, 0.1, 0.25, 0.5, 1.0, 2.0]
CASE_ID = "llvm-issue-122691"


def parse_args() -> argparse.Namespace:
    default_project = Path(os.environ.get("DECADE_BUGS_ROOT", SCRIPT_DIR.parent.parent))
    parser = argparse.ArgumentParser(
        description="Analyze RQ4 Top-5 gains by T2--T4 total resolution lifetime."
    )
    parser.add_argument("--project-dir", default=str(default_project))
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--n-threads", type=int, default=8)
    parser.add_argument("--top-neighbors", type=int, default=10)
    return parser.parse_args()


def calendar_year(timestamp: int) -> int:
    """Recover the source calendar year used by the collected date fields."""
    return dt.datetime.fromtimestamp(int(timestamp), SOURCE_TIMEZONE).year


def merge_duplicate_bug_rows(data: dict[str, Any]) -> dict[str, Any]:
    """Merge multiple fix-commit rows for one tracker bug.

    LLVM Dataset-Patch can contain several linked fix commits for one issue.
    A localization query is a bug, so such rows share one report and contribute
    the union of their eligible fix files.
    """
    first: dict[str, int] = {}
    records: list[dict[str, Any]] = []
    report_tokens: list[list[str]] = []
    struct_tokens: list[list[str]] = []
    duplicate_rows = 0

    for old_idx, source in enumerate(data["records"]):
        bug_id = source["id"]
        if bug_id in first:
            duplicate_rows += 1
            target = records[first[bug_id]]
            target["fix_files"] = sorted(
                set(target["fix_files"]) | set(source["fix_files"])
            )
            target["metadata_components"] = sorted(
                set(target["metadata_components"])
                | set(source["metadata_components"])
            )
            target["is_fuzzer"] = bool(
                target["is_fuzzer"] or source["is_fuzzer"]
            )
            continue

        first[bug_id] = len(records)
        records.append(dict(source))
        report_tokens.append(data["report_tokens"][old_idx])
        struct_tokens.append(data["struct_tokens"][old_idx])

    data["records"] = records
    data["report_tokens"] = report_tokens
    data["struct_tokens"] = struct_tokens
    data["has_struct"] = np.asarray([bool(tokens) for tokens in struct_tokens])
    data["merged_duplicate_rows"] = duplicate_rows
    return data


def prepare_compiler(compiler: str, n_threads: int) -> dict[str, Any]:
    data = merge_duplicate_bug_rows(bm.prepare_compiler(compiler, n_threads))
    years = np.asarray(
        [calendar_year(record["created_at"]) for record in data["records"]]
    )
    data["core_idx"] = np.flatnonzero(years < 2023)
    data["valid_idx"] = np.flatnonzero(years == 2023)
    data["train_idx"] = np.flatnonzero(years < 2024)
    data["test_idx"] = np.flatnonzero(np.isin(years, [2024, 2025]))
    return data


def load_lifecycle(project_dir: Path, compiler: str) -> dict[str, dict[str, str]]:
    path = project_dir / "results" / "rq1" / f"time_intervals_full_{compiler}.csv"
    with path.open(newline="") as handle:
        return {row["instance_id"]: row for row in csv.DictReader(handle)}


def lifecycle_key(compiler: str, bug_id: str) -> str:
    prefix = compiler + "-"
    return bug_id[len(prefix) :] if bug_id.startswith(prefix) else bug_id


def valid_number(value: str | None) -> float | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def top5_hits(
    data: dict[str, Any],
    report_scores: np.ndarray,
    struct_scores: np.ndarray,
    component_evidence: list[dict[str, float]],
    alpha: float,
    beta: float,
    top_neighbors: int,
) -> tuple[list[int], list[int], np.ndarray, np.ndarray]:
    report_norm = bm.normalize_score_rows(report_scores)
    struct_norm = bm.normalize_score_rows(struct_scores)
    fused = (report_norm + alpha * struct_norm) / (1.0 + alpha)
    fused = fused.copy()
    fused[~data["has_struct"][data["test_idx"]]] = report_norm[
        ~data["has_struct"][data["test_idx"]]
    ]

    baseline_hits: list[int] = []
    full_hits: list[int] = []
    for row_i, idx in enumerate(data["test_idx"]):
        baseline_ranked = bm.rank_files(
            report_norm[row_i],
            data["records"],
            data["train_idx"],
            top_neighbors,
            0.0,
            None,
        )
        full_ranked = bm.rank_files(
            fused[row_i],
            data["records"],
            data["train_idx"],
            top_neighbors,
            beta,
            component_evidence[row_i],
        )
        truth = set(data["records"][int(idx)]["fix_files"])
        baseline_hits.append(int(bool(truth.intersection(baseline_ranked[:5]))))
        full_hits.append(int(bool(truth.intersection(full_ranked[:5]))))
    return baseline_hits, full_hits, report_norm, fused


def summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    baseline = np.asarray([row["baseline_hit"] for row in rows], dtype=float)
    full = np.asarray([row["full_hit"] for row in rows], dtype=float)
    return {
        "n": len(rows),
        "baseline_top5": float(baseline.mean()),
        "full_top5": float(full.mean()),
        "delta_pp": float((full.mean() - baseline.mean()) * 100.0),
    }


def summarize_strata(
    rows: list[dict[str, Any]], predicate: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    selected = [row for row in rows if predicate(row)]
    return {
        stratum: summarize_rows(
            [row for row in selected if row["stratum"] == stratum]
        )
        for stratum in ("short", "long")
    }


def truth_rank(ranked: list[str], truth: set[str]) -> int | None:
    for rank, filename in enumerate(ranked, 1):
        if filename in truth:
            return rank
    return None


def case_diagnostic(
    data: dict[str, Any],
    rows: list[dict[str, Any]],
    report_norm: np.ndarray,
    fused: np.ndarray,
    component_evidence: list[dict[str, float]],
    beta: float,
    top_neighbors: int,
) -> dict[str, Any] | None:
    for row_i, row in enumerate(rows):
        if row["id"] != CASE_ID:
            continue
        record = data["records"][int(row["record_idx"])]
        baseline = bm.rank_files(
            report_norm[row_i],
            data["records"],
            data["train_idx"],
            top_neighbors,
            0.0,
            None,
        )
        full = bm.rank_files(
            fused[row_i],
            data["records"],
            data["train_idx"],
            top_neighbors,
            beta,
            component_evidence[row_i],
        )
        truth = set(record["fix_files"])
        return {
            "id": record["id"],
            "year": row["year"],
            "stratum": row["stratum"],
            "T2_T4_days": row["T2_T4_days"],
            "structured_fingerprint": record["struct_text"],
            "actual_fix_files": record["fix_files"],
            "baseline_true_file_rank": truth_rank(baseline, truth),
            "full_true_file_rank": truth_rank(full, truth),
            "baseline_top10": baseline[:10],
            "full_top10": full[:10],
        }
    return None


def analyze_compiler(
    compiler: str,
    data: dict[str, Any],
    project_dir: Path,
    alpha: float,
    beta: float,
    top_neighbors: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    lifecycle = load_lifecycle(project_dir, compiler)
    train_lifetimes: list[float] = []
    for idx in data["train_idx"]:
        record = data["records"][int(idx)]
        value = valid_number(
            lifecycle[lifecycle_key(compiler, record["id"])]["T2_T4_days"]
        )
        if value is not None:
            train_lifetimes.append(value)
    threshold = float(np.median(np.asarray(train_lifetimes, dtype=float)))

    report_scores, struct_scores = bm.score_split(
        data, data["train_idx"], data["test_idx"]
    )
    component_evidence = bm.build_component_evidence(
        report_scores, data["records"], data["train_idx"]
    )
    baseline, full, report_norm, fused = top5_hits(
        data,
        report_scores,
        struct_scores,
        component_evidence,
        alpha,
        beta,
        top_neighbors,
    )

    rows: list[dict[str, Any]] = []
    for row_i, idx in enumerate(data["test_idx"]):
        record = data["records"][int(idx)]
        value = valid_number(
            lifecycle[lifecycle_key(compiler, record["id"])]["T2_T4_days"]
        )
        if value is None:
            continue
        rows.append(
            {
                "id": record["id"],
                "record_idx": int(idx),
                "year": calendar_year(record["created_at"]),
                "T2_T4_days": value,
                "stratum": "long" if value >= threshold else "short",
                "baseline_hit": baseline[row_i],
                "full_hit": full[row_i],
                "has_fingerprint": bool(data["has_struct"][int(idx)]),
                "fingerprint_tokens": int(record["struct_tokens"]),
                "report_tokens": len(data["report_tokens"][int(idx)]),
                "is_fuzzer": bool(record["is_fuzzer"]),
                "fix_file_count": len(record["fix_files"]),
            }
        )

    years = {
        str(year): {
            stratum: summarize_rows(
                [
                    row
                    for row in rows
                    if row["year"] == year and row["stratum"] == stratum
                ]
            )
            for stratum in ("short", "long")
        }
        for year in (2024, 2025)
    }
    pooled = summarize_strata(rows, lambda row: True)

    feature_summary = {}
    for stratum in ("short", "long"):
        group = [row for row in rows if row["stratum"] == stratum]
        feature_summary[stratum] = {
            "n": len(group),
            "nonempty_fingerprint_rate": float(
                np.mean([row["has_fingerprint"] for row in group])
            ),
            "median_fingerprint_tokens": float(
                np.median([row["fingerprint_tokens"] for row in group])
            ),
            "median_report_tokens": float(
                np.median([row["report_tokens"] for row in group])
            ),
        }

    result = {
        "counts": {
            "unique_records": len(data["records"]),
            "merged_duplicate_rows": data["merged_duplicate_rows"],
            "core_train_before_2023": len(data["core_idx"]),
            "validation_2023": len(data["valid_idx"]),
            "final_train_before_2024": len(data["train_idx"]),
            "test_2024_2025": len(data["test_idx"]),
        },
        "T2_T4_threshold_days": threshold,
        "years": years,
        "pooled": pooled,
        "report_features": feature_summary,
        "robustness_slices": {
            "non_fuzzer_marked": summarize_strata(
                rows, lambda row: not row["is_fuzzer"]
            ),
            "single_file_fix": summarize_strata(
                rows, lambda row: row["fix_file_count"] == 1
            ),
        },
        "case": case_diagnostic(
            data,
            rows,
            report_norm,
            fused,
            component_evidence,
            beta,
            top_neighbors,
        ),
    }
    return result, rows


def write_csv(path: Path, results: dict[str, Any]) -> None:
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "compiler",
                "year",
                "stratum",
                "N",
                "baseline_top5",
                "full_top5",
                "delta_pp",
                "T2_T4_threshold_days",
            ]
        )
        for compiler in ("gcc", "llvm"):
            result = results["compilers"][compiler]
            for year in ("2024", "2025"):
                for stratum in ("short", "long"):
                    metric = result["years"][year][stratum]
                    writer.writerow(
                        [
                            compiler.upper(),
                            year,
                            stratum,
                            metric["n"],
                            f'{metric["baseline_top5"]:.12f}',
                            f'{metric["full_top5"]:.12f}',
                            f'{metric["delta_pp"]:.12f}',
                            f'{result["T2_T4_threshold_days"]:.12f}',
                        ]
                    )


def main() -> None:
    args = parse_args()
    project_dir = Path(args.project_dir).resolve()
    output_dir = (
        Path(args.output_dir).resolve()
        if args.output_dir
        else project_dir / "results" / "rq4"
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    prepared = {
        compiler: prepare_compiler(compiler, args.n_threads)
        for compiler in ("gcc", "llvm")
    }
    tuning = bm.select_global_weights(
        prepared, ALPHA_GRID, BETA_GRID, args.top_neighbors
    )
    alpha = float(tuning["selected"]["alpha"])
    beta = float(tuning["selected"]["beta"])

    results: dict[str, Any] = {
        "protocol": {
            "lifecycle_measure": "T2_T4_days",
            "core_train": "created calendar year < 2023",
            "validation": "created calendar year = 2023",
            "final_train": "created calendar year < 2024",
            "test": "created calendar year in {2024, 2025}",
            "strata": "compiler-specific final-training median; short < median, long >= median",
            "alpha_grid": ALPHA_GRID,
            "beta_grid": BETA_GRID,
            "selected_alpha": alpha,
            "selected_beta": beta,
            "top_neighbors": args.top_neighbors,
            "primary_metric": "Top-5 file hit",
        },
        "compilers": {},
    }
    for compiler, data in prepared.items():
        result, _ = analyze_compiler(
            compiler,
            data,
            project_dir,
            alpha,
            beta,
            args.top_neighbors,
        )
        results["compilers"][compiler] = result

    json_path = output_dir / "lifecycle_localization_2024_2025.json"
    csv_path = output_dir / "lifecycle_localization_2024_2025.csv"
    json_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
    write_csv(csv_path, results)
    print(f"wrote {json_path}")
    print(f"wrote {csv_path}")


if __name__ == "__main__":
    main()
