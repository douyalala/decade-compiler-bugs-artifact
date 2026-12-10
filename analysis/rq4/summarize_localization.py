"""Recompute report-level outcomes, aggregate metrics, and paired intervals from ranks."""

import argparse
import csv
import gzip
import json
from pathlib import Path

import numpy as np
from scipy.stats import binomtest

METHODS = ("bm25", "bge", "hybrid")
COMPILERS = ("gcc", "llvm")
ROOT = Path(__file__).resolve().parents[2]


def dump_csv(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def outcomes(rankings, queries, files):
    lookup = {f: i for i, f in enumerate(files)}
    out = []
    for ranking, q in zip(rankings, queries, strict=True):
        truth = set(q["truth"])
        wanted = [lookup[f] for f in truth if f in lookup]
        ranks = np.flatnonzero(np.isin(ranking, wanted)) + 1
        ap = sum(j / r for j, r in enumerate(ranks, 1)) / len(truth)
        out.append([*(int(bool(len(ranks)) and ranks[0] <= k) for k in (1, 5, 10)), ap])
    return np.array(out)


def paired(base, full):
    delta = full - base
    rng = np.random.default_rng(3062025)
    samples = np.empty((10000, 2))
    for i in range(0, len(samples), 100):
        indices = rng.integers(len(delta), size=(100, len(delta)))
        samples[i : i + 100] = delta[indices].mean(axis=1)
    lo, hi = np.percentile(samples, [2.5, 97.5], axis=0)
    better = int((delta[:, 0] > 0).sum())
    worse = int((delta[:, 0] < 0).sum())
    return {
        "better": better,
        "worse": worse,
        "p": binomtest(better, better + worse).pvalue if better + worse else 1.0,
        "delta_pp": 100 * delta[:, 0].mean(),
        "lo_pp": 100 * lo[0],
        "hi_pp": 100 * hi[0],
        "delta_MAP": delta[:, 1].mean(),
        "lo_MAP": lo[1],
        "hi_MAP": hi[1],
    }


def summarize(output):
    metrics = []
    tests = []
    ceilings = []
    for scope in ["2022", "2023", "2024", "lifecycle"]:
        for compiler in COMPILERS:
            folder = output / scope / compiler

            def read(name, folder=folder):
                return json.loads((folder / name).read_text())

            files = read("files.json")
            history = set(files)
            split = read("split.json")
            queries = split["queries"]
            groups = {"all": np.ones(len(queries), bool)}
            if scope == "2024":
                groups["fuzzer"] = np.array([q["fuzzer"] for q in queries], bool)
                groups["unmarked"] = ~groups["fuzzer"]
            if scope == "lifecycle":
                for group in ("short", "long"):
                    for year in (2024, 2025, None):
                        ix = np.array(
                            [
                                q["stratum"] == group
                                and (year is None or q["year"] == year)
                                for q in queries
                            ]
                        )
                        groups[f"{year}_{group}" if year else group] = ix
            arrays = {
                "popularity": outcomes(
                    np.broadcast_to(
                        read("popularity.json"), (len(queries), len(files))
                    ),
                    queries,
                    files,
                )
            }
            for path in sorted(folder.glob("*.npz")):
                with np.load(path) as z:
                    arrays[path.stem] = outcomes(z["ranking"], queries, files)
            with gzip.open(folder / "outcomes.csv.gz", "wt", newline="") as f:
                w = csv.writer(f)
                w.writerow(["method", "row", "File@1", "File@5", "File@10", "AP"])
                for method, arr in arrays.items():
                    for q, row in zip(queries, arr):
                        w.writerow([method, q["row"], *row])
            for group, ix in groups.items():
                n = int(ix.sum())
                meta = {"scope": scope, "compiler": compiler, "group": group, "n": n}
                covered = sum(
                    bool(history.intersection(q["truth"]))
                    for q, v in zip(queries, ix)
                    if v
                )
                ceilings.append(dict(**meta, covered=covered))
                for name, arr in arrays.items():
                    s = arr[ix].sum(axis=0)
                    assert s[0] <= s[1] <= s[2] <= covered
                    metrics.append(
                        dict(
                            **meta,
                            method=name,
                            hit1=int(s[0]),
                            hit5=int(s[1]),
                            hit10=int(s[2]),
                            MAP=s[3] / n,
                        )
                    )
                for method in METHODS:
                    base = arrays[method + "_base"][ix][:, [1, 3]]
                    full = arrays[method + "_full"][ix][:, [1, 3]]
                    tests.append(dict(**meta, method=method, **paired(base, full)))
    dump_csv(output / "metrics.csv", metrics)
    dump_csv(output / "paired.csv", tests)
    dump_csv(output / "ceilings.csv", ceilings)
    from localization_tables import build

    build(output)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=ROOT / "results/rq4")
    summarize(p.parse_args().output)
