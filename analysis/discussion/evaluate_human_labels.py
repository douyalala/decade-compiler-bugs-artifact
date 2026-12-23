#!/usr/bin/env python3
"""Score the fuzzer/non-fuzzer classifier against the author annotations.

``data/human-annotations`` is the ground truth: 200 reports labelled by hand
into four channels and six symptoms. This script scores the published
classifier and the revised one against those labels and writes the counts the
Discussion section quotes.

    python3 analysis/discussion/evaluate_human_labels.py
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common.paths import DATA_ROOT, RESULTS_ROOT, result_dir  # noqa: E402

LABELS = DATA_ROOT / "human-annotations"
OUT = result_dir("discussion")
METHODS = {"published": OUT / "marker_only.json",
           "revised": OUT / "fuzzer_user_classification_full.json"}
TARGET = OUT / "human-label-metrics.json"
POSITIVE = {"confirmed": {"fuzzer"},
            "including_likely": {"fuzzer", "likely-fuzzer"}}


def annotations():
    rows = []
    for compiler in ("gcc", "llvm"):
        rows.extend(json.loads(line) for line in
                    (LABELS / f"{compiler}.jsonl").read_text().splitlines() if line.strip())
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("duplicate annotation id")
    return rows


def predictions():
    out = {}
    for method, path in METHODS.items():
        data = json.loads(path.read_text())
        out[method] = {f"{compiler.lower()}-{row['instance_id']}": bool(row["is_fuzzer"])
                       for compiler, records in data.items() for row in records}
    return out


def score(rows, predicted, positive):
    counts = Counter()
    for row in rows:
        if row["channel"] != "non-fuzzer" and row["channel"] not in positive:
            continue
        truth = row["channel"] in positive
        guess = predicted[row["id"]]
        counts[("T" if truth == guess else "F") + ("P" if guess else "N")] += 1
    tp, fn, fp = counts["TP"], counts["FN"], counts["FP"]
    return dict(n=sum(counts.values()), tp=tp, tn=counts["TN"], fp=fp, fn=fn,
                positives=tp + fn, predicted_positives=tp + fp, correct=tp + counts["TN"],
                accuracy=100 * (tp + counts["TN"]) / sum(counts.values()),
                recall=100 * tp / (tp + fn) if tp + fn else None,
                precision=100 * tp / (tp + fp) if tp + fp else None)


def main():
    rows = annotations()
    predicted = predictions()
    strata = Counter((r["id"].split("-")[0], predicted["published"][r["id"]])
                     for r in rows)
    with (OUT / "retained.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("compiler", "predicted", "n"))
        writer.writerows((c, label, n) for (c, label), n in sorted(strata.items()))
    markers = {f"{c.lower()}-{r['instance_id']}": r["matched_by"]
               for c, records in json.loads(METHODS["published"].read_text()).items()
               for r in records}
    audit = {}
    for r in rows:
        audit.setdefault(markers[r["id"]], Counter())[r["channel"]] += 1
    (OUT / "marker-audit.json").write_text(json.dumps(audit, indent=2) + "\n")
    changed = [key for key, value in predicted["published"].items()
               if predicted["revised"][key] != value]
    summary = dict(annotations=dict(total=len(rows),
                                    channel=Counter(row["channel"] for row in rows),
                                    symptom=Counter(row["symptom"] for row in rows),
                                    by_compiler=Counter(row["id"].split("-")[0] for row in rows)),
                   relabelled=dict(count=len(changed), ids=sorted(changed)),
                   scores={method: {bucket: score(rows, predicted[method], positive)
                                    for bucket, positive in POSITIVE.items()}
                           for method in METHODS})
    TARGET.write_text(json.dumps(summary, indent=2) + "\n")
    decisions = OUT / "human-label-decisions.jsonl"
    decisions.write_text("".join(
        json.dumps(dict(id=row["id"], author=row["channel"], symptom=row["symptom"],
                        published=predicted["published"][row["id"]],
                        revised=predicted["revised"][row["id"]])) + "\n"
        for row in sorted(rows, key=lambda row: row["id"])))
    print(f"annotations: {len(rows)}  channel {dict(summary['annotations']['channel'])}")
    for method in METHODS:
        for bucket in POSITIVE:
            s = summary["scores"][method][bucket]
            print(f"{method:9s} {bucket:16s} n={s['n']:3d} tp={s['tp']:3d} fp={s['fp']:3d} "
                  f"fn={s['fn']:2d} accuracy={s['accuracy']:.1f} recall={s['recall']:.1f} "
                  f"precision={s['precision']:.1f}")
    print(f"relabelled by the revision: {len(changed)}")
    print(f"-> {TARGET}")


if __name__ == "__main__":
    main()
