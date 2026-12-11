#!/usr/bin/env python3
"""Score the symptom classifier against the six-way author labels.

The author labelled every sampled report into one of five symptoms plus
``outside`` (reports whose symptom nobody disputes). This script runs the
published keyword classifier over the same instances and writes the confusion
matrix the Discussion section reports.

    python3 analysis/discussion/evaluate_symptom_labels.py
"""
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common.component_keyword_analysis import (  # noqa: E402
    classify_instances_by_keywords, classify_llvm_instances_by_labels)
from common.paths import DATA_ROOT, result_dir  # noqa: E402

LABELS = DATA_ROOT / "human-annotations"
OUT = result_dir("discussion")
CLASSES = ("Crash", "Correctness", "Miscompilation", "Diagnostic", "Misoptimization")
UNASSIGNED = "Uncategorized"


def annotations(compiler):
    """instance_id -> author symptom, parsed from the sanitized id."""
    rows = [json.loads(line) for line in (LABELS / f"{compiler}.jsonl").read_text().splitlines() if line.strip()]
    prefix = "gcc-" if compiler == "gcc" else "llvm-"
    out = {}
    for row in rows:
        if not row["id"].startswith(prefix):
            raise ValueError(f"{row['id']} does not belong to {compiler}")
        out[row["id"][len(prefix):]] = row
    return out


def evaluate(rows):
    matrix = Counter((row["author"], row["predicted"]) for row in rows)
    classes = {c: dict(correct=matrix[c, c],
                       predicted=sum(n for (_, p), n in matrix.items() if p == c),
                       author=sum(n for (a, _), n in matrix.items() if a == c)) for c in CLASSES}
    return dict(n=len(rows), classes=classes, outside_unassigned=matrix["outside", UNASSIGNED],
                confusion={a: {p: matrix[a, p] for p in (*CLASSES, UNASSIGNED)}
                           for a in (*CLASSES, "outside")})


def main():
    rows = []
    for compiler, classify in (("gcc", classify_instances_by_keywords),
                               ("llvm", classify_llvm_instances_by_labels)):
        authors = annotations(compiler)
        seen = set()
        for shard in sorted((DATA_ROOT / "dataset_full" / compiler).glob("*.json")):
            sample = [row for row in json.loads(shard.read_bytes()) if row["instance_id"] in authors]
            for label, group in classify(sample).items():
                for instance in group["instances"]:
                    row = authors[instance]
                    if instance in seen:
                        raise ValueError(f"{compiler}: {instance} classified twice")
                    if row["symptom"] not in (*CLASSES, "outside"):
                        raise ValueError(f"{row['id']}: unexpected symptom {row['symptom']}")
                    seen.add(instance)
                    rows.append(dict(id=row["id"], compiler=compiler,
                                     author=row["symptom"], predicted=label))
        if seen != set(authors):
            raise ValueError(f"{compiler}: {len(set(authors) - seen)} annotated reports missing "
                             "from Dataset-Full")
    summary = {group: evaluate([row for row in rows if group in ("all", row["compiler"])])
               for group in ("gcc", "llvm", "all")}
    (OUT / "symptom-sample-decisions.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows))
    (OUT / "symptom-sample-metrics.json").write_text(json.dumps(summary, indent=2) + "\n")
    for group, result in summary.items():
        correct = sum(v["correct"] for v in result["classes"].values())
        predicted = sum(v["predicted"] for v in result["classes"].values())
        author = sum(v["author"] for v in result["classes"].values())
        print(f"{group:4s} n={result['n']:3d} correct={correct:3d} predicted={predicted:3d} "
              f"author={author:3d} outside-unassigned={result['outside_unassigned']}")
    print(f"-> {OUT / 'symptom-sample-metrics.json'}")


if __name__ == "__main__":
    main()
