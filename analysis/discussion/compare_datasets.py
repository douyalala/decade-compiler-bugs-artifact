#!/usr/bin/env python3
"""Compare Dataset-Full and Dataset-Patch using the supplied RQ1 and channel data.

Each original record contributes to its layer's distribution. Retention uses
Full reports, counting a report once if any Patch record matches it.
"""
import argparse
import csv
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import component_keyword_analysis as classifier  # noqa: E402
from common.paths import DATA_ROOT, PROJECT_ROOT, RESULTS_ROOT  # noqa: E402

DISCUSSION = RESULTS_ROOT / "discussion"
SYMPTOMS = ("Crash", "Correctness", "Miscompilation", "Diagnostic", "Misoptimization", "Uncategorized")
CHANNELS = ("Fuzzer-found", "Non-fuzzer-marked")
PRIORITIES = ("P1", "P2", "P3", "P4", "P5")
PHASES = ("T2_T4", "T2_T3", "T3_T4", "T1_T2")
UNLABELLED = "(unlabelled)"


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def index(rows):
    by_report = {str(row["instance_id"]): row for row in rows}
    if len(by_report) != len(rows):
        raise ValueError("Duplicate report key in a Full input")
    return by_report


def shards(compiler, layer):
    folder = DATA_ROOT / f"dataset_{layer}" / compiler.lower()
    files = sorted(folder.glob("*.json"))
    if not files:
        raise FileNotFoundError(folder)
    for path in files:
        name = path.relative_to(PROJECT_ROOT).as_posix()
        for offset, raw in enumerate(json.loads(path.read_bytes())):
            yield name, offset, raw


def intervals(row, compiler):
    days = {}
    for phase in PHASES:
        if compiler == "LLVM" and phase == "T1_T2":
            continue
        text = row[phase + "_days"]
        value = float(text) if text else None
        days[phase] = value if value is not None and math.isfinite(value) and value >= 0 else None
    return days


def metadata(compiler, shard, offset, raw, patch):
    # Apply the RQ1 rule to the fields available in this layer. No surrogate title.
    classify = (classifier.classify_instances_by_keywords if compiler == "GCC"
                else classifier.classify_llvm_instances_by_labels)
    symptom, = [key for key, value in classify([raw]).items() if value["count"]]
    iid = str(raw["instance_id"])
    key = iid.removeprefix(compiler.lower() + "-") if patch else iid
    row = dict(compiler=compiler, shard=shard, offset=offset, instance_id=iid, report=key,
               fix_commit=raw.get("fix_commit"), symptom=symptom, has_summary=bool(raw.get("summary")),
               component=classifier.metadata_components(raw, compiler))
    if compiler == "LLVM":
        row["component_family"] = sorted({s.partition(":")[0] for s in row["component"]})
    else:
        row["priority"] = raw.get("priority")
    return row


def paired_layers(compiler, flags):
    channel = index(flags)
    times = index(read_csv(RESULTS_ROOT / "rq1" / f"time_intervals_full_{compiler.lower()}.csv"))
    full = {}
    for name, i, raw in shards(compiler, "full"):
        row = metadata(compiler, name, i, raw, False)
        key = row["report"]
        flag = channel[key]["is_fuzzer"]
        if key in full or not isinstance(flag, bool):
            raise ValueError(f"Invalid Full report or channel flag for {compiler} {key}")
        row.update(channel=CHANNELS[0 if flag else 1], days=intervals(times[key], compiler),
                   t4_source=times[key]["t4_source"])
        full[key] = row
    if full.keys() != channel.keys() or full.keys() != times.keys():
        raise ValueError(f"Full report IDs disagree with channel or lifecycle data for {compiler}")

    patch = []
    matches = Counter()
    for name, i, raw in shards(compiler, "patch"):
        if not all((raw.get(field) or "").strip() for field in ("fix_commit", "fix_patch", "test_patch")):
            raise ValueError(f"Incomplete patch evidence at {name}[{i}]")
        row = metadata(compiler, name, i, raw, True)
        report = full[row["report"]]
        row.update(full_symptom=report["symptom"], channel=report["channel"],
                   days=report["days"], t4_source=report["t4_source"])
        patch.append(row)
        matches[row["report"]] += 1
    for key, row in full.items():
        row.update(patch_rows=matches[key], has_patch=matches[key] > 0)
    return list(full.values()), patch


def display(value):
    return "NA" if value is None else f"{value:.2f}"


def percentage(n, total):
    return display(100 * n / total if total else None)


def durations(rows, phase):
    for row in rows:
        days = row["days"]
        # Both stages of the discussion use the common, chronologically valid RQ1 subset.
        if phase in ("T2_T3", "T3_T4") and any(days[p] is None for p in PHASES[:3]):
            continue
        if days[phase] is not None:
            yield days[phase]


def lifecycle(compiler, full, patch):
    for phase in PHASES:
        if compiler == "LLVM" and phase == "T1_T2":
            continue
        f, p = (list(durations(group, phase)) for group in (full, patch))
        fm, pm = (statistics.median(values) if values else None for values in (f, p))
        yield dict(compiler=compiler, phase=phase,
                   population="T3-valid" if phase in ("T2_T3", "T3_T4") else "valid interval",
                   full_n=len(f), full_median_days=display(fm),
                   patch_n=len(p), patch_median_days=display(pm),
                   delta_days=display(pm - fm if f and p else None))


def counts(rows, dimension):
    if dimension in ("component", "component_family"):
        return Counter(label for row in rows for label in (row[dimension] or [UNLABELLED]))
    freq = Counter(row[dimension] for row in rows)
    if dimension == "priority":
        freq["P1+P2"] = freq["P1"] + freq["P2"]
        freq["missing"] = len(rows) - sum(freq[p] for p in PRIORITIES)
    return freq


def retention(compiler, dimension, category, total, retained):
    return dict(compiler=compiler, dimension=dimension, category=category, full_n=total,
                retained_n=retained, retention_pct=percentage(retained, total))


def compare(compiler, full, patch, output):
    selected = [report for report in full if report["has_patch"]]
    output["retention"].append(retention(compiler, "overall", "All", len(full), len(selected)))
    output["lifecycle"].extend(lifecycle(compiler, full, patch))
    groups = {"symptom": SYMPTOMS, "channel": CHANNELS, "component": ()}
    if compiler == "GCC":
        groups["priority"] = PRIORITIES + ("P1+P2", "missing")
    else:
        groups["component_family"] = ()
    # Keep file order stable across compilers.
    for dim in ("symptom", "channel", "priority", "component", "component_family"):
        if dim not in groups:
            continue
        f, p, k = (counts(rows, dim) for rows in (full, patch, selected))
        order = groups[dim]
        if not order:
            order = sorted((f.keys() | p.keys()) - {UNLABELLED}, key=lambda g: (-f[g], g))
            order.append(UNLABELLED)
        for group in order:
            missing = dim == "priority" and group == "missing"
            a = len(full) - (f["missing"] if dim == "priority" else 0)
            b = len(patch) - (p["missing"] if dim == "priority" else 0)
            if missing:
                a = b = 0
            delta = 100 * (p[group] / b - f[group] / a) if a and b else None
            retained = retention(compiler, dim, group, f[group], k[group])
            if not missing:
                output["retention"].append(retained)
            output.setdefault(dim, []).append(dict(
                compiler=compiler, category=group,
                full_n=f[group], full_denom=a or "NA", full_pct=percentage(f[group], a),
                patch_n=p[group], patch_denom=b or "NA", patch_pct=percentage(p[group], b),
                delta_pp=display(delta), retained_n="NA" if missing else k[group],
                retention_pct="NA" if missing else retained["retention_pct"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DISCUSSION / "representativeness")
    parser.add_argument("--records", action="store_true", help="also export the two record-level JSONL files")
    args = parser.parse_args()
    flags = json.loads((DISCUSSION / "fuzzer_user_classification_full.json").read_bytes())
    output = {"retention": [], "lifecycle": []}
    records = {"full_reports": [], "patch_records": []}
    for compiler in ("GCC", "LLVM"):
        full, patch = paired_layers(compiler, flags[compiler])
        compare(compiler, full, patch, output)
        if args.records:
            records["full_reports"].extend(full)
            records["patch_records"].extend(patch)
        print(f"{compiler}: {len(full)} Full reports, {len(patch)} Patch records")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in output.items():
        with (args.output_dir / (name + ".csv")).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    if args.records:
        for name, rows in records.items():
            with (args.output_dir / (name + ".jsonl")).open("w", encoding="utf-8") as stream:
                for row in rows:
                    print(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")), file=stream)


if __name__ == "__main__":
    main()
