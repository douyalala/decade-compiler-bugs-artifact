#!/usr/bin/env python3
"""Record how much of Dataset-Full carries a component label or a symptom.

The manuscript quotes the LLVM shares (76.3% component-labelled, 38.7%
symptom-classified) when it warns that the two compilers have different
coverage. Recompute them here rather than quoting a table.

    python3 analysis/discussion/coverage_counts.py
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common.component_keyword_analysis import is_llvm_component  # noqa: E402
from common.paths import DATA_ROOT, RESULTS_ROOT, result_dir  # noqa: E402

OUT = result_dir("discussion")


def instances(compiler):
    for shard in sorted((DATA_ROOT / "dataset_full" / compiler).glob("*.json")):
        yield from json.loads(shard.read_bytes())


def labelled(instance):
    labels = instance.get("component" if compiler == "gcc" else "label") or []
    if isinstance(labels, str):
        labels = [labels]
    check = is_llvm_component if compiler == "llvm" else bool
    return any(check(label) for label in labels if label)


def symptom_classified(compiler):
    """Instances that fell into a symptom class; Uncategorized means unclassified."""
    path = RESULTS_ROOT / "rq1" / f"{compiler}_symptom_distribution_full.csv"
    with path.open() as stream:
        return sum(int(row["count"]) for row in csv.DictReader(stream)
                   if row["category"] != "Uncategorized")


summary = {}
for compiler in ("gcc", "llvm"):
    rows = list(instances(compiler))
    summary[compiler] = dict(total=len(rows),
                             component_labelled=sum(1 for row in rows if labelled(row)),
                             symptom_classified=symptom_classified(compiler),
                             component_input=f"data/dataset_full/{compiler}/*.json",
                             symptom_input=f"results/rq1/{compiler}_symptom_distribution_full.csv")
    entry = summary[compiler]
    print(f"{compiler}: total={entry['total']} component-labelled={entry['component_labelled']} "
          f"({100 * entry['component_labelled'] / entry['total']:.1f}%) "
          f"symptom-classified={entry['symptom_classified']} "
          f"({100 * entry['symptom_classified'] / entry['total']:.1f}%)")
(OUT / "coverage-counts.json").write_text(json.dumps(summary, indent=2) + "\n")
print(f"-> {OUT / 'coverage-counts.json'}")
