"""Within-report permutations for the comment acceleration falsification test."""
from bisect import bisect_left, bisect_right
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from itertools import accumulate
import json
import random

import numpy as np

from common.paths import DATA_ROOT
from common.time_interval_analysis import extract_comment_timestamps, get_first_acceleration_time

SEED = 20261223
ROUNDS = 999
UTC = timezone.utc


def movable_spans(times, end):
    """Keep ties at the start and the Git endpoint, and any straddling gap."""
    first = bisect_right(times, times[0]) - 1
    left, right = bisect_left(times, end), bisect_right(times, end)
    # When T4 lies strictly inside a gap, exclude the gap itself.
    stop = left if left < right else left - 1
    start = right - 1 if left < right else left
    gaps = [b - a for a, b in zip(times, times[1:])]
    parts = [(first, min(stop, len(gaps))), (max(first, start), len(gaps))]
    return gaps, [(i, j) for i, j in parts if j - i > 1 and len(set(gaps[i:j])) > 1]


def permute(rng, times, end, gaps, spans):
    shuffled = gaps.copy()
    for i, j in spans:
        segment = gaps[i:j]
        keep_left = times[i] in (times[0], end)
        keep_right = times[j] == end
        # A zero at either protected boundary would create an extra tie.
        while True:
            rng.shuffle(segment)
            if (not keep_left or segment[0] > 0) and (not keep_right or segment[-1] > 0):
                break
        shuffled[i:j] = segment
    return list(accumulate(shuffled, initial=times[0]))


def simulate(record):
    compiler, key, times, end, observed = record
    rng = random.Random(f"{SEED}|{compiler}|{key}")
    gaps, spans = movable_spans(times, end)
    if not spans:
        return key, np.full(ROUNDS, observed, dtype=np.int64)
    stamps = np.full(ROUNDS, -1, dtype=np.int64)
    for i in range(ROUNDS):
        trial = permute(rng, times, end, gaps, spans)
        candidate = get_first_acceleration_time(
            [datetime.fromtimestamp(t, UTC) for t in trial], strict=True
        )
        if candidate is not None:
            stamps[i] = int(candidate.timestamp())
    return key, stamps


def inputs(compiler, intervals):
    seen = set()
    for shard in sorted((DATA_ROOT / "dataset_full" / compiler).glob("*.json")):
        for report in json.loads(shard.read_bytes()):
            key = str(report["instance_id"])
            if key in seen:
                raise ValueError(f"Duplicate report {key}")
            seen.add(key)
            row = intervals[key]
            if row["t4_status"] != "valid":
                continue
            times = extract_comment_timestamps(report.get("comment_details") or [])
            if len(times) < 5:
                continue
            seconds = [int(t.replace(tzinfo=UTC).timestamp()) for t in times]
            yield compiler, key, seconds, row["T4"], row["T3"]
    if seen != intervals.keys():
        raise ValueError(f"Full and interval IDs differ for {compiler}")


def rebuild(compiler, intervals, workers, dest):
    records = list(inputs(compiler, intervals))
    ids = [r[1] for r in records]
    # Schedule long threads first, then restore input order for the archive.
    records.sort(key=lambda r: -len(r[2]))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        simulated = dict(pool.map(simulate, records, chunksize=8))
    dest.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        dest, ids=ids, seed=SEED, t3=np.stack([simulated[k] for k in ids]),
        T2=[intervals[k]["T2"] for k in ids], T4=[intervals[k]["T4"] for k in ids],
    )
    return set(ids)


def summarize(archive, intervals, assignments, eligible):
    with np.load(archive, allow_pickle=False) as data:
        ids = data["ids"].tolist()
        simulated = data["t3"]
        t2, t4 = data["T2"], data["T4"]
        if data["seed"].item() != SEED or simulated.shape != (len(ids), ROUNDS):
            raise ValueError("Unexpected permutation parameters")
    if len(ids) != len(set(ids)) or not assignments.keys() <= set(ids):
        raise ValueError("Shuffled reports and assignment pairs disagree")
    if set(ids) != eligible:
        raise ValueError("Eligible reports and shuffled reports disagree")
    for col, values in (("T2", t2), ("T4", t4)):
        if not np.array_equal(values, [intervals[k][col] for k in ids]):
            raise ValueError(f"Archive has different {col} values")
    observed = np.array([intervals[k]["T3"] for k in ids])
    assigned = np.array([assignments.get(k, -1) for k in ids])
    for j, trial in enumerate(simulated.T, 1):
        selected = (t2 <= trial) & (trial <= t4)
        matched = selected & (assigned >= 0)
        if not matched.any():
            raise ValueError(f"No jointly valid assignment pairs in round {j}")
        before = np.median(trial[selected] - t2[selected]) / 86400
        after = np.median(t4[selected] - trial[selected]) / 86400
        yield dict(
            round=j, n=int(selected.sum()), pre=before, post=after, gap=before-after,
            paired_n=int(matched.sum()),
            actual_distance=np.median(np.abs(observed[matched]-assigned[matched])) / 86400,
            shuffled_distance=np.median(np.abs(trial[matched]-assigned[matched])) / 86400,
        )
