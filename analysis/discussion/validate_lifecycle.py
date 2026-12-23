"""Reproduce the T3 falsification and assignment checks using only the supplied data."""
import argparse
import csv
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.paths import DATA_ROOT, RESULTS_ROOT
from common.time_interval_analysis import HAS_RUPTURES
from discussion import shuffle_intervals as simulation

OUTPUT = RESULTS_ROOT / "discussion/lifecycle"
DAY = 86400


def seconds(iso):
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def save(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_times(compiler):
    times = {}
    with (RESULTS_ROOT / f"rq1/time_intervals_full_{compiler}.csv").open() as src:
        for row in csv.DictReader(src):
            key = row["instance_id"]
            t2, t3, t4 = (seconds(row[k]) if row[k] else -1 for k in ("T2", "T3", "T4"))
            if key in times or t2 < 0 or (t2 <= t3 <= t4) != (row["valid_decomposition"] == "True"):
                raise ValueError(f"Inconsistent interval for {compiler} {key}")
            times[key] = dict(T2=t2, T3=t3, T4=t4, t4_status=row["t4_status"])
    return times


def first(events, tracker):
    """An ambiguous initial holder or earlier identity blocks later replacements."""
    if not events:
        return None, "no_assignment_event"
    if any(not e.get("when") for e in events):
        return None, "unknown_time"
    ordered = sorted(events, key=lambda e: seconds(e["when"]))
    if tracker == "bugzilla" and ordered[0]["old"] in ("unknown", "person"):
        return None, "initial_assignee_uncertain"
    for event in ordered:
        kind = event["new" if tracker == "bugzilla" else "kind"]
        if kind == "unknown":
            return None, "unknown_identity"
        if kind == "person":
            return seconds(event["when"]), "observable"
    return None, "placeholders_only"


def assignment(record, created):
    if "github" not in record:
        t, reason = first(record["bugzilla"], "bugzilla")
        return t, reason, "gcc_bugzilla" if t is not None else ""
    github = record["github"]
    g, reason = first(github, "github")
    if "bz_id" not in record:
        if record["linkage"] not in ("native", "unlinked"):
            return None, "mapping_conflict", ""
    else:
        if seconds(record["bz_created"]) != created:
            return None, "date_conflict", ""
        b, why = first(record["bugzilla"], "bugzilla")
        if why in ("initial_assignee_uncertain", "unknown_time", "unknown_identity"):
            return None, why, ""
        if b is None and record["bz_final"] in ("person", "unknown"):
            return None, "initial_assignee_uncertain", ""
        if b is not None and (g is None or b <= g):
            if any(e["kind"] == "unknown" and
                   (not e.get("when") or seconds(e["when"]) < b) for e in github):
                return None, "unknown_identity", ""
            return b, "observable", "llvm_bugzilla"
    return g, reason, "github" if g is not None else ""


def pairs(compiler, times, output):
    with gzip.open(DATA_ROOT / f"lifecycle/{compiler}_assignments.json.gz", "rt") as stream:
        events = json.load(stream)
    by_id = {r["id"]: r for r in events}
    if len(by_id) != len(events) or by_id.keys() != times.keys():
        raise ValueError("Tracker and Full report IDs disagree")
    observed, records = {}, []
    for key, r in times.items():
        if not r["T2"] <= r["T3"] <= r["T4"]:
            continue
        t, reason, source = assignment(by_id[key], r["T2"])
        if t is not None:
            if t < r["T2"]:
                reason = "pre_creation"
            elif t > r["T4"]:
                reason = "after_T4"
            else:
                observed[key] = t
                reason = "paired"
        records.append(dict(
            instance_id=key, **r, assignment=t, source=source, status=reason,
            signed_days=(r["T3"]-t)/DAY if key in observed else None,
            absolute_days=abs(r["T3"]-t)/DAY if key in observed else None,
        ))
    save(output / f"{compiler}_pairs.csv", records)
    differences = [times[k]["T3"] - t for k, t in observed.items()]
    direct = dict(
        compiler=compiler, n=len(observed), denominator=len(records),
        pct=100*len(observed)/len(records), signed_days=median(differences)/DAY,
        absolute_days=median(map(abs, differences))/DAY,
    )
    return observed, direct


def stages(compiler, times, boundaries, sample, split):
    pre = median(t-times[k]["T2"] for k, t in boundaries.items())/DAY
    post = median(times[k]["T4"]-t for k, t in boundaries.items())/DAY
    return dict(compiler=compiler, sample=sample, split=split, n=len(boundaries),
                pre=pre, post=post, gap=pre-post)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--simulate", action="store_true", help="Regenerate all 999 shuffled orders")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.simulate and not HAS_RUPTURES:
        parser.error("The declared ruptures version is required for --simulate")
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=True)
    comparisons, distance, matched = [], [], []
    for compiler in ("gcc", "llvm"):
        times = read_times(compiler)
        actual = {k: r["T3"] for k, r in times.items() if r["T2"] <= r["T3"] <= r["T4"]}
        assigned, direct = pairs(compiler, times, out)
        distance.append(direct)
        file = Path("shuffles") / f"{compiler}.npz"
        if args.simulate:
            archive = out / file
            eligible = simulation.rebuild(compiler, times, args.workers, archive)
        else:
            archive = OUTPUT / file
            eligible = {r[1] for r in simulation.inputs(compiler, times)}
        if not actual.keys() <= eligible:
            raise ValueError("A valid split lacks enough timestamped records")
        trials = list(simulation.summarize(archive, times, assigned, eligible))
        save(out / f"{compiler}_rounds.csv", trials)
        mid = {k: median(r[k] for r in trials) for k in trials[0] if k != "round"}
        comparisons.append(stages(compiler, times, actual, "all_valid", "observed"))
        comparisons.append(dict(compiler=compiler, sample="all_valid", split="shuffled",
                                **{k: mid[k] for k in ("n", "pre", "post", "gap")}))
        comparisons.append(stages(compiler, times, {k: actual[k] for k in assigned},
                                  "paired", "observed"))
        comparisons.append(stages(compiler, times, assigned, "paired", "assignment"))
        matched.append(dict(compiler=compiler, rounds=len(trials), eligible=len(eligible),
                            pool=len(assigned), n=mid["paired_n"], observed_days=mid["actual_distance"],
                            shuffled_days=mid["shuffled_distance"]))
        print(compiler, len(eligible), "eligible,", len(actual), "valid,", len(assigned), "paired")
    save(out / "t3_stages.csv", comparisons)
    save(out / "t3_assignment.csv", distance)
    save(out / "t3_matched.csv", matched)


if __name__ == "__main__":
    main()
