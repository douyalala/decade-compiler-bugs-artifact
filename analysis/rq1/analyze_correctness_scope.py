"""Compute the Dataset-Full Correctness scope breakdown.

The analysis applies the five-way symptom classifier, retains classified
bugs, and partitions them by language-facing tracker components or labels.
It writes CSV and JSON summaries to ``results/rq1``.
"""

import csv
import glob
import json
import os
import sys
from typing import Any, Dict, Iterable, List


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(SCRIPT_DIR)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from common.component_keyword_analysis import (  # noqa: E402
    classify_instances_by_keywords,
    classify_llvm_instances_by_labels,
)
from common.loaders import load_instances  # noqa: E402
from common.paths import DATA_ROOT, result_dir  # noqa: E402

DATASET_ROOT = str(DATA_ROOT)
OUTPUT_DIR = str(result_dir("rq1"))


REAL_CATEGORIES = (
    "Crash",
    "Correctness",
    "Miscompilation",
    "Diagnostic",
    "Misoptimization",
)

# GCC's Bugzilla component field contains one component per report.
GCC_SCOPE_COMPONENTS = frozenset(
    {
        "c",
        "c++",
        "fortran",
        "ada",
        "d",
        "go",
        "modula2",
        "objc",
        "objc++",
        "libstdc++",
    }
)

# LLVM language-facing labels used for the scope partition. A report with
# multiple matching labels is counted once.
LLVM_SCOPE_LABELS = frozenset(
    {
        "clang:frontend",
        "clang:headers",
        "flang:frontend",
        "HLSL",
        "libc++",
    }
)


def _load_dataset(subdir: str) -> List[Dict[str, Any]]:
    paths = sorted(glob.glob(os.path.join(DATASET_ROOT, subdir, "*.json")))
    if not paths:
        raise FileNotFoundError(
            f"No JSON shards found under {os.path.join(DATASET_ROOT, subdir)}"
        )
    instances: List[Dict[str, Any]] = []
    for path in paths:
        instances.extend(load_instances(path))
    return instances


def _category_by_id(classification: Dict[str, Any]) -> Dict[str, str]:
    """Map each classified instance id to its single symptom category."""
    category_by_id: Dict[str, str] = {}
    for category in (*REAL_CATEGORIES, "Uncategorized"):
        for instance_id in classification[category]["instances"]:
            if instance_id in category_by_id:
                raise ValueError(f"Instance assigned more than once: {instance_id}")
            category_by_id[instance_id] = category
    return category_by_id


def _is_in_scope(instance: Dict[str, Any], compiler: str) -> bool:
    if compiler == "GCC":
        return str(instance.get("component", "")).strip() in GCC_SCOPE_COMPONENTS
    if compiler == "LLVM":
        labels = instance.get("label") or []
        if isinstance(labels, str):
            labels = [labels]
        if not isinstance(labels, list):
            return False
        return bool(
            {label.strip() for label in labels if isinstance(label, str)}
            & LLVM_SCOPE_LABELS
        )
    raise ValueError(f"Unknown compiler: {compiler}")


def _summarise(
    compiler: str,
    instances: Iterable[Dict[str, Any]],
    classification: Dict[str, Any],
) -> Dict[str, Any]:
    rows = list(instances)
    category_by_id = _category_by_id(classification)
    classified = [
        instance
        for instance in rows
        if category_by_id.get(instance.get("instance_id")) in REAL_CATEGORIES
    ]
    classified_ids = [instance.get("instance_id") for instance in classified]
    if len(classified_ids) != len(set(classified_ids)):
        raise ValueError("Dataset contains duplicate instance_id values")

    scope = [instance for instance in classified if _is_in_scope(instance, compiler)]
    outside = [instance for instance in classified if not _is_in_scope(instance, compiler)]
    partitions = {"scope": scope, "outside_scope": outside}

    result: Dict[str, Any] = {
        "classified_n": len(classified),
        "correctness_n": sum(
            category_by_id[instance["instance_id"]] == "Correctness"
            for instance in classified
        ),
        "partitions": {},
    }
    for name, partition in partitions.items():
        partition_n = len(partition)
        correctness_n = sum(
            category_by_id[instance["instance_id"]] == "Correctness"
            for instance in partition
        )
        result["partitions"][name] = {
            "n": partition_n,
            "correctness_n": correctness_n,
            "share_of_classified_pct": 100.0 * partition_n / len(classified),
            "correctness_share_pct": (
                100.0 * correctness_n / partition_n if partition_n else 0.0
            ),
        }
    return result


def _write_outputs(summaries: Dict[str, Dict[str, Any]]) -> None:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    csv_path = os.path.join(OUTPUT_DIR, "correctness_scope_breakdown.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "compiler",
                "partition",
                "partition_n",
                "correctness_n",
                "classified_n",
                "share_of_classified_pct",
                "correctness_share_pct",
            ],
            lineterminator="\n",
        )
        writer.writeheader()
        for compiler, summary in summaries.items():
            for partition, values in summary["partitions"].items():
                writer.writerow(
                    {
                        "compiler": compiler,
                        "partition": partition,
                        "partition_n": values["n"],
                        "correctness_n": values["correctness_n"],
                        "classified_n": summary["classified_n"],
                        "share_of_classified_pct": f'{values["share_of_classified_pct"]:.6f}',
                        "correctness_share_pct": f'{values["correctness_share_pct"]:.6f}',
                    }
                )

    json_path = os.path.join(OUTPUT_DIR, "correctness_scope_breakdown.json")
    payload = {
        "definitions": {
            "classified_denominator": "bugs assigned to one of the five symptom categories",
            "scope_prevalence_denominator": "all classified bugs",
            "within_outside_correctness_denominator": "the corresponding scope partition",
            "gcc_component_field": "component",
            "gcc_scope_components": sorted(GCC_SCOPE_COMPONENTS),
            "llvm_label_field": "label",
            "llvm_scope_labels": sorted(LLVM_SCOPE_LABELS),
            "multi_label_rule": "count an LLVM report once if it carries any listed label",
        },
        "summaries": summaries,
    }
    with open(json_path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, indent=2)

    print(f"wrote {csv_path}")
    print(f"wrote {json_path}")


def main() -> None:
    gcc = _load_dataset("dataset_full/gcc")
    llvm = _load_dataset("dataset_full/llvm")
    summaries = {
        "GCC": _summarise(
            "GCC", gcc, classify_instances_by_keywords(gcc)
        ),
        "LLVM": _summarise(
            "LLVM", llvm, classify_llvm_instances_by_labels(llvm)
        ),
    }
    for compiler, summary in summaries.items():
        print(
            f"{compiler}: classified={summary['classified_n']} "
            f"correctness={summary['correctness_n']}"
        )
        for partition, values in summary["partitions"].items():
            print(
                f"  {partition}: n={values['n']} "
                f"correctness={values['correctness_n']} "
                f"share={values['share_of_classified_pct']:.3f}% "
                f"correctness_rate={values['correctness_share_pct']:.3f}%"
            )
    _write_outputs(summaries)


if __name__ == "__main__":
    main()
