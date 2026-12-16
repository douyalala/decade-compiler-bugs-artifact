"""Reproduce the annual and five-year symptom comparisons in Section 4.1."""

import argparse
import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.component_keyword_analysis import (
    classify_instances_by_keywords,
    classify_llvm_instances_by_labels,
)
from common.paths import DATA_ROOT, RESULTS_ROOT

PHASES = ("T2_T4_days", "T2_T3_days", "T3_T4_days")
PRIORITIES = ("P1", "P2", "P3", "P4", "P5")
DEFAULT_OUTPUT = RESULTS_ROOT / "rq2/symptom_channel_trends"


def index(rows):
    by_id = {}
    for row in rows:
        key = str(row["instance_id"])
        if key in by_id:
            raise ValueError(f"Duplicate report {key}")
        by_id[key] = row
    return by_id


def reports(compiler, labels):
    """Join the same Full rows used by RQ1 with the revised discovery labels."""
    name = compiler.lower()
    classify = (
        classify_instances_by_keywords
        if compiler == "GCC"
        else classify_llvm_instances_by_labels
    )
    with (RESULTS_ROOT / "rq1" / f"time_intervals_full_{name}.csv").open() as src:
        intervals = index(csv.DictReader(src))
    seen = set()
    for shard in sorted((DATA_ROOT / "dataset_full" / name).glob("*.json")):
        rows = json.loads(shard.read_bytes())
        categories = {
            str(key): cat
            for cat, group in classify(rows).items()
            for key in group["instances"]
        }
        for row in rows:
            key = str(row["instance_id"])
            if key in seen or key not in intervals or key not in labels:
                raise ValueError(f"Invalid join for {name} {key}")
            seen.add(key)
            marked = labels[key]["is_fuzzer"]
            if not isinstance(marked, bool):
                raise TypeError(f"Missing channel for {name} {key}")
            date = row.get("created_at")
            if not isinstance(date, str) or len(date) < 4 or not date[:4].isdigit():
                continue
            year = int(date[:4])
            if not 2016 <= year <= 2025:
                continue
            report = {
                "year": year,
                "symptom": categories[key],
                "marked": marked,
                "priority": row.get("priority"),
            }
            for phase in PHASES:
                days = float(intervals[key][phase] or "nan")
                report[phase] = days if math.isfinite(days) and days >= 0 else None
            yield report
    if seen != intervals.keys() or seen != labels.keys():
        raise ValueError(f"{name}: report IDs differ across inputs")


def pct(n, d):
    return 100 * n / d if d else None


def summarize(tables, compiler, period, rows):
    for symptom in ("Crash", "Miscompilation"):
        key = {"compiler": compiler, "period": period, "symptom": symptom}
        matches = [r for r in rows if r["symptom"] == symptom]
        n = len(matches)
        marked = sum(r["marked"] for r in matches)
        tables["counts"].append(
            dict(
                **key,
                total=n,
                fuzzer=marked,
                unmarked=n - marked,
                fuzzer_pct=pct(marked, n),
            )
        )
        for channel, flag in [
            ("All", None),
            ("fuzzer-found", True),
            ("non-fuzzer-marked", False),
        ]:
            group = [r for r in rows if flag is None or r["marked"] == flag]
            subset = [r for r in group if r["symptom"] == symptom]
            classified = sum(r["symptom"] != "Uncategorized" for r in group)
            cell = dict(**key, channel=channel, n=len(subset))
            tables["symptom_shares"].append(
                dict(
                    **cell,
                    all_n=len(group),
                    classified_n=classified,
                    unclassified_n=len(group) - classified,
                    pct_all=pct(len(subset), len(group)),
                    pct_classified=pct(len(subset), classified),
                )
            )
            if compiler == "GCC":
                counts = Counter(
                    r["priority"] for r in subset if r["priority"] in PRIORITIES
                )
                valid = sum(counts.values())
                high = counts["P1"] + counts["P2"]
                score = sum(counts[p] * i for i, p in enumerate(PRIORITIES, 1))
                priority = dict(
                    **cell,
                    valid_n=valid,
                    missing=len(subset) - valid,
                    high_n=high,
                    high_pct=pct(high, valid),
                    mean=score / valid if valid else None,
                )
                for p in PRIORITIES:
                    priority[p] = counts[p]
                    priority[p + "_pct"] = pct(counts[p], valid)
                tables["priority"].append(priority)
            life = cell.copy()
            for phase in PHASES:
                values = [r[phase] for r in subset if r[phase] is not None]
                life[phase + "_n"] = len(values)
                life[phase + "_median"] = median(values) if values else None
            tables["lifecycle"].append(life)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    labels = json.loads(
        (RESULTS_ROOT / "discussion/fuzzer_user_classification_full.json").read_bytes()
    )
    tables = {"annual": defaultdict(list), "periods": defaultdict(list)}
    for compiler in ("GCC", "LLVM"):
        full = list(reports(compiler, index(labels[compiler])))
        for year in range(2016, 2026):
            summarize(
                tables["annual"], compiler, year, [r for r in full if r["year"] == year]
            )
        for start in (2016, 2021):
            summarize(
                tables["periods"],
                compiler,
                f"{start}-{start + 4}",
                [r for r in full if start <= r["year"] < start + 5],
            )
    for mode, results in tables.items():
        path = args.output / mode
        path.mkdir(parents=True, exist_ok=True)
        for name, rows in results.items():
            with (path / f"{name}.csv").open("w", newline="") as target:
                writer = csv.DictWriter(
                    target, fieldnames=list(rows[0]), lineterminator="\n"
                )
                writer.writeheader()
                writer.writerows(rows)


if __name__ == "__main__":
    main()
