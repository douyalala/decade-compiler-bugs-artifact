"""Creation years, complete-case lifecycle statistics and symptom subgroups."""
import csv
import json
import math
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import mean, median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.component_keyword_analysis import (  # noqa: E402
    classify_instances_by_keywords, classify_llvm_instances_by_labels)
from common.paths import DATA_ROOT, RESULTS_ROOT  # noqa: E402
from rq1.compare_sun_2016 import SUN  # noqa: E402

OUT = RESULTS_ROOT / "rq1"


def records(layer, compiler):
    for part in sorted((DATA_ROOT / ("dataset_" + layer) / compiler).glob("*.json")):
        yield from json.loads(part.read_bytes())


def write_csv(name, rows):
    with (OUT / name).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def subgroup(record, compiler):
    if compiler == "gcc":
        if not classify_instances_by_keywords([record])["Crash"]["count"]:
            return None
        keys = set(record.get("keywords") or [])
        if keys & {"ice-on-valid-code", "ice-on-invalid-code", "ice-checking", "error-recovery"}:
            return "ice"
        if keys & {"compile-time-hog", "memory-hog"}:
            return "resource"
        if keys & {"assemble-failure", "link-failure", "compare-debug-failure"}:
            return "build"
        return "title"
    if not classify_llvm_instances_by_labels([record])["Uncategorized"]["count"]:
        return None
    labels = record.get("label") or []
    return "empty" if not labels else "migration" if labels == ["bugzilla"] else "other"


def valid(row, phase):
    value = row[phase + "_days"]
    return bool(value) and math.isfinite(float(value)) and float(value) >= 0


def lifecycle(compiler, dates):
    with (OUT / f"time_intervals_full_{compiler}.csv").open(newline="") as handle:
        times = list(csv.DictReader(handle))
    if len(times) != len(dates) or {r["instance_id"]: r["T2"][:10] for r in times} != dates:
        raise ValueError(f"Full and lifecycle records disagree for {compiler}")
    phases = ("T2_T4", "T2_T3", "T3_T4")
    complete = [r for r in times if all(valid(r, field) for field in phases)]
    for phase, group in (("T1_T2", "T1-valid"), ("T2_T4", "All"),
                         *((field, "T3-valid") for field in phases)):
        subset = complete if group == "T3-valid" else [r for r in times if valid(r, phase)]
        values = [float(r[phase + "_days"]) for r in subset]
        base = SUN[compiler].get("T1_T2_regressions" if phase == "T1_T2" else phase)
        for stat in (mean, median):
            x = stat(values)
            sun = base[stat.__name__] if base and group != "T3-valid" else "N/R"
            yield dict(compiler=compiler.upper(), group=group, interval=phase, stat=stat.__name__,
                       sun=sun, n=len(subset), raw=x, days=f"{x:.2f}")


def main():
    years, counts, groups, table = {}, {}, [], []
    for compiler in ("gcc", "llvm"):
        dates, parts = {}, Counter()
        for row in records("full", compiler):
            key = str(row["instance_id"])
            created = row["created_at"]
            if key in dates or not 2016 <= date.fromisoformat(created).year <= 2025:
                raise ValueError(f"Invalid Full cohort row {compiler} {key}")
            dates[key] = created
            label = subgroup(row, compiler)
            if label:
                parts[label] += 1
        years[compiler] = Counter(int(d[:4]) for d in dates.values())
        patch_rows = 0
        for row in records("patch", compiler):
            key = row["instance_id"].removeprefix(compiler + "-")
            day = datetime.fromtimestamp(row["created_at"], timezone.utc).date().isoformat()
            if day != dates[key]:
                raise ValueError(f"Patch date does not match Full for {compiler} {key}")
            patch_rows += 1
        with (DATA_ROOT / "human-annotations" / f"{compiler}.jsonl").open() as handle:
            annotated = [json.loads(line)["id"].removeprefix(compiler + "-") for line in handle]
        if len(set(annotated)) != len(annotated) or not set(annotated) <= dates.keys():
            raise ValueError(f"Unmatched annotation for {compiler}")
        counts[compiler] = dict(full=len(dates), patch_rows=patch_rows,
                                annotations=len(annotated))
        total = sum(parts.values())
        if compiler == "gcc":
            parts["resource+build"] = parts["resource"] + parts["build"]
        for group, n in parts.items():
            groups.append(dict(compiler=compiler, group=group, n=n, denominator=total,
                               percent=100 * n / total))
        table.extend(lifecycle(compiler, dates))
    (OUT / "cohort_counts.json").write_text(json.dumps(counts, indent=2) + "\n")
    write_csv("annual.csv", [
        dict(year=y, GCC=years["gcc"][y], LLVM=years["llvm"][y],
             total=years["gcc"][y] + years["llvm"][y]) for y in range(2016, 2026)])
    write_csv("subgroup_counts.csv", groups)
    write_csv("table4.csv", table)


if __name__ == "__main__":
    main()

