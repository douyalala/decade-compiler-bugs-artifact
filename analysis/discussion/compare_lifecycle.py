"""Reproduce the GCC annotation and GCC/LLVM T3 comparisons offline."""

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.paths import DATA_ROOT, RESULTS_ROOT
from discussion import compare_datasets as datasets
from discussion import lifecycle_history as history


COMPONENT = {"GCC": "c++", "LLVM": "clang:frontend"}
GROUPS = {"detected": "AC", "undetected": "B", "valid": "A", "outside": "BC",
          "invalid_detected": "C"}


def write_csv(path, rows, fields=None):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields or list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def full_reports(compiler, flags, events, pairs):
    """Join the Full metadata, revised discovery labels and RQ1 intervals once per report."""
    times = datasets.index(datasets.read_csv(
        RESULTS_ROOT / "rq1" / f"time_intervals_full_{compiler.lower()}.csv"))
    channels = datasets.index(flags)
    for shard, offset, raw in datasets.shards(compiler, "full"):
        row = datasets.metadata(compiler, shard, offset, raw, False)
        key = row["report"]
        t = times.pop(key)
        days = datasets.intervals(t, compiler)
        detected = bool(t["T3"])
        valid = all(days[k] is not None for k in ("T2_T3", "T3_T4", "T2_T4"))
        if detected != (t["has_valid_T3"] == "True") or (valid and not detected):
            raise ValueError(f"Inconsistent T3 flag for {compiler} {key}")
        row["group"] = "A" if valid else "C" if detected else "B"
        row["channel"] = datasets.CHANNELS[0 if channels.pop(key)["is_fuzzer"] else 1]
        row["total_days"] = days["T2_T4"]
        if events is not None and compiler == "GCC" and days["T1_T2"] is not None:
            pairs.append(history.replay(int(key), raw["known_to_fail"], t, events.pop(int(key))))
        yield row
    if times or channels:
        raise ValueError(f"Extra interval or discovery labels for {compiler}")


def profile(compiler, group, rows, total, components, output):
    values = {}

    def record(dimension, category, count, denom, days=None):
        if dimension == "days":
            value = median(days) if days else None
        else:
            value = 100 * count / denom if denom else None
        values[dimension, category] = value
        output.append(dict(compiler=compiler, group=group, dimension=dimension, category=category,
                           n=count, denominator=denom, value=datasets.display(value),
                           unit="days" if dimension == "days" else "percent"))

    n = len(rows)
    record("size", "Full", n, total)
    for dim, categories in (("symptom", datasets.SYMPTOMS), ("channel", datasets.CHANNELS)):
        counts = Counter(r[dim] for r in rows)
        for category in categories:
            record(dim, category, counts[category], n)
    counts = Counter(tag for r in rows for tag in set(r["component"] or [datasets.UNLABELLED]))
    for tag in components:
        record("component", tag, counts[tag], n)
    if compiler == "GCC":
        priorities = Counter(r["priority"] for r in rows)
        record("priority", "P1+P2", priorities["P1"] + priorities["P2"],
               sum(priorities[k] for k in datasets.PRIORITIES))
    days = [r["total_days"] for r in rows if r["total_days"] is not None]
    record("days", "T2_T4", len(days), len(days), days)
    return values


def contrasts(compiler, rows, profiles):
    components = sorted({x for r in rows for x in r["component"]} | {datasets.UNLABELLED})
    groups = {name: [r for r in rows if r["group"] in keys] for name, keys in GROUPS.items()}
    values = {name: profile(compiler, name, group, len(rows), components, profiles)
              for name, group in groups.items()}
    for left, right in (("detected", "undetected"), ("valid", "outside")):
        def difference(dim, key):
            a, b = values[left][dim, key], values[right][dim, key]
            return datasets.display(a - b if a is not None and b is not None else None)

        yield dict(compiler=compiler, left=left, right=right,
                   n_left=len(groups[left]), n_right=len(groups[right]),
                   crash_pp=difference("symptom", "Crash"), component=COMPONENT[compiler],
                   component_pp=difference("component", COMPONENT[compiler]),
                   fuzzer_pp=difference("channel", "Fuzzer-found"),
                   priority_pp=difference("priority", "P1+P2") if compiler == "GCC" else "NA",
                   no_component_pp=difference("component", datasets.UNLABELLED) if compiler == "LLVM" else "NA",
                   total_left=datasets.display(values[left]["days", "T2_T4"]),
                   total_right=datasets.display(values[right]["days", "T2_T4"]),
                   total_change_days=difference("days", "T2_T4"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=datasets.DISCUSSION / "lifecycle")
    parser.add_argument("--t3-only", action="store_true", help="Rebuild only the three T3 tables")
    args = parser.parse_args()
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    labels = json.loads((datasets.DISCUSSION / "fuzzer_user_classification_full.json").read_bytes())
    events = None
    if not args.t3_only:
        events = {}
        with (DATA_ROOT / "lifecycle/gcc_known_to_fail.jsonl").open() as stream:
            for line in stream:
                record = json.loads(line)
                if record["id"] in events:
                    raise ValueError("Duplicate GCC history")
                events[record["id"]] = record["events"]

    pairs, profiles, comparisons, membership = [], [], [], []
    for compiler in COMPONENT:
        reports = list(full_reports(compiler, labels[compiler], events, pairs))
        membership.extend(dict(compiler=compiler, instance_id=r["report"], group=r["group"]) for r in reports)
        comparisons.extend(contrasts(compiler, reports, profiles))
    if events:
        raise ValueError("History outside the GCC T1-valid population")
    if not args.t3_only:
        summary = history.summarize(pairs)
        (out / "history_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        fields = ("id status T2 initial_state initial_eligible first_when timing lag_days first_eligible "
                  "first_release T1 pair first_days snapshot_days change_days").split()
        write_csv(out / "paired.csv", sorted(pairs, key=lambda r: r["id"]), fields)
    write_csv(out / "t3_membership.csv", membership)
    write_csv(out / "t3_profiles.csv", profiles)
    write_csv(out / "t3_comparison.csv", comparisons)
    print(f"Wrote {len(pairs)} GCC histories and {len(membership)} T3 classifications to {out}")


if __name__ == "__main__":
    main()
