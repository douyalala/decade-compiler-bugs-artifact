#!/usr/bin/env python3
"""Reporter ablation and classified-symptom comparisons on the revised labels.

Two things the Discussion section reports:

* how much of the fuzzer/non-fuzzer decision survives without the reporter
  identity feature (``ablation.json``);
* how the Crash/Miscompilation share differs between fuzzer-found and
  non-fuzzer-marked bugs once unclassified reports are removed
  (``symptom-comparisons.json``).

    python3 analysis/discussion/ablation_reporter.py
"""
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common.paths import result_dir  # noqa: E402

OUT = result_dir("discussion")
DECISIONS = OUT / "human-label-decisions.jsonl"
REVISED = OUT / "fuzzer_user_classification_full.json"


def metrics(rows, likely, prediction):
    counts = Counter()
    for row in rows:
        label = row["author"]
        if label == "unknown" or (not likely and label == "likely-fuzzer"):
            continue
        counts[label != "non-fuzzer", row[prediction]] += 1
    tp, fp, tn, fn = (counts[key] for key in
                      [(True, True), (False, True), (False, False), (True, False)])
    return dict(n=counts.total(), tp=tp, fp=fp, tn=tn, fn=fn,
                accuracy=(tp + tn) / counts.total(),
                precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None)


def main():
    sample = {row["id"]: row for row in
              map(json.loads, DECISIONS.read_text().splitlines())}
    rows = []
    for compiler, reports in json.loads(REVISED.read_text()).items():
        for report in reports:
            key = compiler.lower() + "-" + report["instance_id"]
            if key not in sample:
                continue
            reference = sample[key]
            other = bool(report["keyword_hit"] or report["registry_keys"])
            full = bool(report["identity_marker"] or other)
            if full != report["is_fuzzer"] or full != reference["revised"]:
                raise ValueError(f"{key}: published, revised and ablation labels disagree")
            rows.append(dict(id=key, author=reference["author"],
                             reporter=report["identity_marker"], text=report["keyword_hit"],
                             registry=report["registry_keys"],
                             with_reporter=full, without_reporter=other))
    labels = Path(__file__).resolve().parents[2] / "data" / "human-annotations"
    ids = {json.loads(s)["id"] for path in labels.glob("*.jsonl")
           for s in path.read_text().splitlines()}
    if set(sample) != ids or len(rows) != len(ids) or {row["id"] for row in rows} != ids:
        raise ValueError(f"expected {len(ids)} annotated reports, assembled {len(rows)}")
    rows.sort(key=lambda row: row["id"])
    (OUT / "ablation-decisions.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows))

    results = {scope: {prediction: metrics(rows, likely, prediction)
                       for prediction in ("with_reporter", "without_reporter")}
               for scope, likely in [("confirmed", False), ("including_likely", True)]}
    results["changed_by_author_label"] = Counter(
        row["author"] for row in rows if row["with_reporter"] != row["without_reporter"])
    (OUT / "ablation.json").write_text(json.dumps(results, indent=2) + "\n")

    comparisons = {}
    inputs = [REVISED, DECISIONS]
    for compiler in ("gcc", "llvm"):
        path = OUT / f"fuzzer_user_symptom_{compiler}.csv"
        inputs.append(path)
        groups = {}
        with path.open() as stream:
            for row in csv.DictReader(stream):
                total = int(row["total"])
                classified = total - int(row["Uncategorized_count"])
                numerator = int(row["Crash_count"]) + int(row["Miscompilation_count"])
                if sum(int(v) for k, v in row.items() if k.endswith("_count")) != total:
                    raise ValueError(f"{path.name}: {row['group']} counts do not sum to total")
                groups[row["group"]] = dict(numerator=numerator, total=total, classified=classified,
                                            overall_share=numerator / total,
                                            classified_share=numerator / classified)
        marked, unmarked = groups["fuzzer-found"], groups["non-fuzzer-marked"]
        comparisons[compiler] = dict(
            groups=groups,
            overall_ratio=marked["overall_share"] / unmarked["overall_share"],
            classified_ratio=marked["classified_share"] / unmarked["classified_share"])
    (OUT / "symptom-comparisons.json").write_text(json.dumps(comparisons, indent=2) + "\n")
    (OUT / "input-hashes.json").write_text(json.dumps(
        {str(path.relative_to(OUT.parent)): hashlib.sha256(path.read_bytes()).hexdigest()
         for path in inputs}, indent=2) + "\n")

    for scope in ("confirmed", "including_likely"):
        for prediction in ("with_reporter", "without_reporter"):
            m = results[scope][prediction]
            print(f"{scope:16s} {prediction:17s} n={m['n']:3d} accuracy={100*m['accuracy']:.1f} "
                  f"recall={100*m['recall']:.1f} precision={100*m['precision']:.1f}")
    for compiler, value in comparisons.items():
        print(f"{compiler}: overall ratio {value['overall_ratio']:.3f} "
              f"classified ratio {value['classified_ratio']:.3f}")
    print(f"-> {OUT / 'ablation.json'}")


if __name__ == "__main__":
    main()
