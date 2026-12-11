#!/usr/bin/env python3
"""Summarise the revised fuzzer/non-fuzzer split for Dataset-Full and Dataset-Patch.

Mirrors the summary table in ``results/rq2`` but reads the revised labels, so
the manuscript's headline shares (7.97% on GCC Full, 4.56% on LLVM Full) can be
recomputed inside the artifact.

    python3 analysis/discussion/summarise_channels.py
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common.paths import result_dir  # noqa: E402
from rq2.classify_fuzzer_user import (  # noqa: E402
    _load_dataset, _summarise, classify_patch_from_full)

OUT = result_dir("discussion")
REVISED = OUT / "fuzzer_user_classification_full.json"
TARGET = OUT / "fuzzer_user_summary.csv"


def main():
    revised = json.loads(REVISED.read_text())
    rows = []
    for compiler, subdir in (("GCC", "gcc"), ("LLVM", "llvm")):
        full = revised[compiler]
        patch = classify_patch_from_full(_load_dataset(f"dataset_patch/{subdir}"), full)
        rows.append(_summarise(full, compiler, "Full"))
        rows.append(_summarise(patch, compiler, "Patch"))
    with TARGET.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["compiler", "dataset", "total", "fuzzer_count", "user_count",
                         "fuzzer_pct", "matched_by_reporter", "matched_by_keyword"])
        for row in rows:
            writer.writerow([row["compiler"], row["dataset"], row["total"],
                             row["fuzzer_count"], row["user_count"], f"{row['fuzzer_pct']:.2f}",
                             row["matched_by_reporter"], row["matched_by_keyword"]])
    for row in rows:
        print(f"{row['compiler']:>4s} {row['dataset']:>5s}: total={row['total']:>6d} "
              f"fuzzer={row['fuzzer_count']:>4d} ({row['fuzzer_pct']:5.2f}%)")
    print(f"-> {TARGET}")


if __name__ == "__main__":
    main()
