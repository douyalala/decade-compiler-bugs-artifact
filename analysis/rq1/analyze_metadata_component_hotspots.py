#!/usr/bin/env python3
"""Measure actual fix-file concentration within tracker components.

Components come only from report metadata: GCC Bugzilla's ``component``
field and LLVM component-bearing labels. Files come only from fix patches.
Each explicit (bug, component) assignment contributes the bug's eligible fix
files to that component; multiple LLVM labels are retained without choosing a
dominant component.
"""
from __future__ import annotations

import csv
import glob
import json
import os
import statistics
import sys
from collections import Counter
from typing import Any


HERE = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.abspath(os.path.join(HERE, ".."))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from common.component_keyword_analysis import metadata_components  # noqa: E402
from common.fix_files import extract_fix_files, normalize_gcc_renames  # noqa: E402
from common.paths import GCC_PATCH_DIR, LLVM_PATCH_DIR, result_dir  # noqa: E402


OUT_DIR = str(result_dir("rq1"))


def load_all(pattern: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(glob.glob(pattern)):
        with open(path) as fh:
            records.extend(json.load(fh))
    return records


def prepare(compiler: str) -> list[dict[str, Any]]:
    directory = GCC_PATCH_DIR if compiler == "gcc" else LLVM_PATCH_DIR
    pattern = os.path.join(str(directory), "*.json")
    records = []
    for item in load_all(pattern):
        files = extract_fix_files(
            item.get("fix_patch", ""),
            fallback_plus_header=compiler == "gcc",
            exclude_python=compiler == "llvm",
        )
        records.append(
            {
                "id": item.get("instance_id", ""),
                "fix_files": files,
                "metadata_components": metadata_components(item, compiler),
            }
        )
    if compiler == "gcc":
        normalize_gcc_renames(records)
    return records


def analyze(compiler: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    component_assignments: Counter[str] = Counter()
    component_files: dict[str, Counter[str]] = {}
    global_files: Counter[str] = Counter()
    eligible_bugs = 0
    component_labeled_bugs = 0
    multi_component_bugs = 0

    for record in records:
        files = record["fix_files"]
        if not files:
            continue
        eligible_bugs += 1
        global_files.update(files)
        components = record["metadata_components"]
        if components:
            component_labeled_bugs += 1
        if len(components) > 1:
            multi_component_bugs += 1
        for component in components:
            component_assignments[component] += 1
            component_files.setdefault(component, Counter()).update(files)

    rows = []
    for component, assignments in component_assignments.most_common():
        file_counts = component_files[component]
        total_pairs = sum(file_counts.values())
        top_files = file_counts.most_common(5)
        rows.append(
            {
                "compiler": compiler,
                "component": component,
                "assignments": assignments,
                "distinct_files": len(file_counts),
                "file_pairs": total_pairs,
                "most_frequent_file": top_files[0][0] if top_files else "",
                "most_frequent_file_count": top_files[0][1] if top_files else 0,
                "top5_file_share_pct": round(
                    100.0 * sum(count for _, count in top_files) / total_pairs, 3
                ) if total_pairs else 0.0,
                "top5_files": [
                    {"file": filename, "count": count}
                    for filename, count in top_files
                ],
            }
        )

    supported_shares = [
        row["top5_file_share_pct"]
        for row in rows
        if row["assignments"] >= 20
    ]
    sorted_global_counts = sorted(global_files.values(), reverse=True)
    top20_n = max(1, round(len(sorted_global_counts) * 0.20))
    global_pairs = sum(sorted_global_counts)
    return {
        "compiler": compiler,
        "dataset_bugs": len(records),
        "eligible_file_bugs": eligible_bugs,
        "component_labeled_eligible_bugs": component_labeled_bugs,
        "component_labeled_coverage_pct": round(
            100.0 * component_labeled_bugs / eligible_bugs, 3
        ) if eligible_bugs else 0.0,
        "multi_component_eligible_bugs": multi_component_bugs,
        "component_assignments": sum(component_assignments.values()),
        "unique_components": len(component_assignments),
        "distinct_fix_files": len(global_files),
        "fix_file_pairs": global_pairs,
        "global_top20pct_file_share_pct": round(
            100.0 * sum(sorted_global_counts[:top20_n]) / global_pairs, 3
        ) if global_pairs else 0.0,
        "median_top5_file_share_components_ge20_pct": round(
            statistics.median(supported_shares), 3
        ) if supported_shares else None,
        "components_ge20": len(supported_shares),
        "components": rows,
    }


def write_csv(results: list[dict[str, Any]], path: str) -> None:
    fields = [
        "compiler", "component", "assignments", "distinct_files", "file_pairs",
        "most_frequent_file", "most_frequent_file_count", "top5_file_share_pct",
    ]
    with open(path, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for result in results:
            for row in result["components"]:
                writer.writerow({field: row[field] for field in fields})


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    results = [analyze(compiler, prepare(compiler)) for compiler in ("gcc", "llvm")]
    json_path = os.path.join(OUT_DIR, "metadata_component_file_hotspots.json")
    csv_path = os.path.join(OUT_DIR, "metadata_component_file_hotspots.csv")
    with open(json_path, "w") as fh:
        json.dump({r["compiler"]: r for r in results}, fh, indent=2)
    write_csv(results, csv_path)
    for result in results:
        summary = {key: value for key, value in result.items() if key != "components"}
        print(json.dumps(summary, indent=2))
        for row in result["components"][:10]:
            print(
                f"  {row['component']:28s} assignments={row['assignments']:5d} "
                f"top={row['most_frequent_file']} top5={row['top5_file_share_pct']:.1f}%"
            )
    print(f"saved {json_path}")
    print(f"saved {csv_path}")


if __name__ == "__main__":
    main()
