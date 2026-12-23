"""Describe GCC reports with mapped T1, grouped by the order of T1 and T2."""

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.time_interval_analysis import build_gcc_version_map
from discussion import compare_datasets as datasets
from rq1.compute_lifecycle_full import _iter_normalized_versions

RELEASES = build_gcc_version_map()
ROUTES = ("exact", "strip_patch_zero", "development_to_dot1", "other_to_dot1")


def release_match(raw):
    """Follow RQ1's first successful candidate for this version."""
    for key in _iter_normalized_versions(raw):
        if key not in RELEASES:
            continue
        version = str(raw).strip()
        if key == version:
            route = "exact"
        elif version == key + ".0":
            route = "strip_patch_zero"
        elif version.count(".") == 1 and version.endswith(".0"):
            route = "development_to_dot1"
        else:
            route = "other_to_dot1"
        return dict(raw=raw, key=key, date=RELEASES[key].date().isoformat(), route=route)
    return dict(raw=raw, key=None, date=None, route="unmapped")


def mapping(versions):
    matches = [release_match(v) for v in versions]
    # Count a report once. Prefer the more direct match when earliest dates tie.
    best = min((m for m in matches if m["date"]),
               key=lambda m: (m["date"], ROUTES.index(m["route"])), default=None)
    return best, matches


def reports():
    times = datasets.index(datasets.read_csv(
        datasets.RESULTS_ROOT / "rq1/time_intervals_full_gcc.csv"))
    labels = datasets.index(json.loads(
        (datasets.DISCUSSION / "fuzzer_user_classification_full.json").read_bytes())["GCC"])
    for shard, offset, raw in datasets.shards("GCC", "full"):
        key = str(raw["instance_id"])
        row = times.pop(key)
        flag = labels.pop(key)["is_fuzzer"]
        best, matches = mapping(raw.get("known_to_fail") or [])
        t1 = best["date"] if best else ""
        t2 = row["T2"][:10]
        if (t1 != row["T1"][:10] or bool(best) != (row["has_T1"] == "True")
                or t2 != raw["created_at"] or not isinstance(flag, bool)):
            raise ValueError(f"Inconsistent dates or channel label for GCC {key}")
        if not best:
            if row["T1_T2_days"]:
                raise ValueError(f"Unmapped T1 with interval for GCC {key}")
            continue
        days = datasets.intervals(row, "GCC")
        elapsed = (date.fromisoformat(t2) - date.fromisoformat(t1)).days
        if days["T1_T2"] != (elapsed if elapsed >= 0 else None):
            raise ValueError(f"Inconsistent T1–T2 for GCC {key}")
        meta = datasets.metadata("GCC", shard, offset, raw, False)
        yield dict(instance_id=key, shard=shard, offset=offset, T1=t1, T2=t2,
                   group="valid" if elapsed >= 0 else "excluded", route=best["route"],
                   matches=matches, symptom=meta["symptom"], is_fuzzer=flag,
                   T2_T4_days=days["T2_T4"])
    if times or labels:
        raise ValueError("Extra GCC interval or discovery records")


def summarize(rows):
    for group in ("valid", "excluded"):
        subset = [r for r in rows if r["group"] == group]
        n = len(subset)
        routes = Counter(r["route"] for r in subset)
        if not n or sum(routes[r] for r in ROUTES) != n:
            raise ValueError(f"Missing group or unknown release route in {group}")
        counts = {r: routes[r] for r in ROUTES}
        counts["Crash"] = sum(r["symptom"] == "Crash" for r in subset)
        counts["Fuzzer-found"] = sum(r["is_fuzzer"] for r in subset)
        for metric, count in counts.items():
            yield group, metric, count, n, datasets.percentage(count, n), "percent"
        days = [r["T2_T4_days"] for r in subset if r["T2_T4_days"] is not None]
        yield (group, "median_T2_T4", len(days), len(days),
               datasets.display(median(days) if days else None), "days")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=datasets.DISCUSSION / "lifecycle")
    parser.add_argument("--records", action="store_true", help="also save mapped reports as JSONL")
    args = parser.parse_args()
    rows = list(reports())
    summary = list(summarize(rows))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with (args.output_dir / "gcc_t1_selection.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("group", "metric", "n", "denominator", "value", "unit"))
        writer.writerows(summary)
    if args.records:
        with (args.output_dir / "gcc_t1_reports.jsonl").open("w", encoding="utf-8") as f:
            for row in rows:
                print(json.dumps(row, separators=(",", ":"), allow_nan=False), file=f)
    print(f"GCC: {len(rows)} reports with mapped T1. {dict(Counter(r['group'] for r in rows))}")


if __name__ == "__main__":
    main()
