"""Temporal retrieval, validation-only model selection, and file-level rankings."""

import argparse
import csv
import itertools
import json
import os
import pickle
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

# Thread-dependent matrix multiplication can reorder near-tied dense hits.
# Set the published BLAS configuration before loading NumPy or bm25s.
if __name__ == "__main__":
    for variable in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
        os.environ[variable] = "1"

import bm25s
import numpy as np
from file_ranking import Evaluation

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results/rq4"
COMPILERS = ("gcc", "llvm")
METHODS = ("bm25", "bge", "hybrid")
YEARS = (2022, 2023, 2024)
K1 = (0.5, 0.8, 1.0, 1.2, 1.5, 2.0)
B = (0.0, 0.25, 0.5, 0.75, 0.9, 1.0)
ALPHA = (0.25, 0.5, 1.0, 1.5, 2.0, 3.0)
BETA = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, allow_nan=False, separators=(",", ":")) + "\n")
    tmp.replace(path)


def inputs(cache, compiler):
    with (cache / f"{compiler}.pickle").open("rb") as handle:
        return pickle.load(handle)


def split(records, year, phase):
    years = np.array(
        [datetime.fromtimestamp(r["created_at"], timezone.utc).year for r in records]
    )
    if phase == "validation":
        return np.flatnonzero(years < year), np.flatnonzero(years == year)
    test = (years >= 2024) & (years <= 2025) if phase == "lifecycle" else years == 2025
    return np.flatnonzero(years <= year), np.flatnonzero(test)


def lexical(tokens, train, query, k1, b):
    index = bm25s.BM25(k1=k1, b=b)
    index.index([tokens[i] for i in train], show_progress=False)
    scores = np.zeros((len(query), len(train)), np.float32)
    for j, i in enumerate(query):
        if tokens[i]:
            scores[j] = index.get_scores(tokens[i])
    return scores


def dense(cache, compiler, channel, train, query):
    def vectors(role):
        return np.load(cache / f"{channel}_{compiler}_{role}.npy", mmap_mode="r")

    return np.maximum(vectors("query")[query] @ vectors("document")[train].T, 0)


def rrf(report, embeddings):
    fused = np.zeros_like(report)
    for scores in (report, embeddings):
        order = np.argsort(-scores, axis=1, kind="stable")
        ranks = np.empty_like(order)
        np.put_along_axis(
            ranks, order, np.arange(1, order.shape[1] + 1)[None, :], axis=1
        )
        fused += np.where(scores > 0, 1 / (60 + ranks), 0).astype(np.float32)
    return fused


def channels(cache, c, d, train, query, k, b, methods):
    if "bge" in methods or "hybrid" in methods:
        embeddings = dense(cache, c, "embeddings", train, query)
    if "bm25" in methods or "hybrid" in methods:
        report = lexical(d["report_tokens"], train, query, k, b)
        fingerprint = lexical(d["struct_tokens"], train, query, k, b)
    for method in methods:
        if method == "bm25":
            yield method, report, fingerprint
        elif method == "hybrid":
            yield method, rrf(report, embeddings), fingerprint
        else:
            yield method, embeddings, dense(cache, c, "fingerprint", train, query)


def validation(task, cache, output):
    year, k, b = task
    methods = ["bge"] if k is None else ["bm25", "hybrid"]
    result = []
    for c in COMPILERS:
        d = inputs(cache, c)
        train, query = split(d["records"], year, "validation")
        for m, report, struct in channels(cache, c, d, train, query, k, b, methods):
            evaluator = Evaluation(d, train, query, report, struct)
            for a in (0, *ALPHA):
                values, mask = evaluator.retrieve(a)
                for beta in (0,) if a == 0 else BETA:
                    hits = evaluator.top5_hits(
                        *evaluator.file_scores(values, mask, beta)
                    )
                    result.append([c, m, k, b, a, beta, len(query), hits])
            del evaluator, values, mask
    save(output / "validation" / str(year) / f"{k}_{b}.json", result)


def select(output, year, grids):
    values = {}
    rows = []
    for path in sorted((grids / "validation" / str(year)).glob("*.json")):
        for c, m, k, b, a, beta, n, h in json.loads(path.read_text()):
            rows.append([c, m, k, b, a, beta, n, h])
            values.setdefault((m, k, b, a, beta), {})[c] = (h, n)
    selected = {}
    for m in METHODS:
        for label in ("base", "full"):
            candidates = []
            for (method, k, b, a, beta), counts in values.items():
                if method != m or bool(a) != (label == "full"):
                    continue
                (gh, gn), (lh, ln) = (counts[c] for c in COMPILERS)
                candidates.append((-(gh * ln + lh * gn), k, b, a, beta))
            expected = (1 if m == "bge" else len(K1) * len(B)) * (
                36 if label == "full" else 1
            )
            assert len(candidates) == expected
            selected[m + "_" + label] = list(min(candidates)[1:])
    folder = output / "validation"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / f"grid-{year}.csv").open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            ["compiler", "method", "k1", "b", "alpha", "beta", "queries", "hit5"]
        )
        writer.writerows(rows)
    save(folder / f"selected-{year}.json", selected)
    return selected


def tune(cache, output, workers):
    tasks = [
        (y, k, b) for y in YEARS for k, b in [*itertools.product(K1, B), (None, None)]
    ]
    with ProcessPoolExecutor(workers) as pool:
        list(pool.map(partial(validation, cache=cache, output=cache), tasks))
    for year in YEARS:
        select(output, year, cache)


def export_rankings(cache, output, year, phase, compiler):
    d = inputs(cache, compiler)
    records = d["records"]
    train, query = split(records, year, phase)
    selected = json.loads((output / "validation" / f"selected-{year}.json").read_text())
    folder = output / ("lifecycle" if phase == "lifecycle" else str(year)) / compiler
    if phase == "test" and year == 2024:
        save(
            output / "inputs" / f"{compiler}.json",
            [
                {
                    "row": i,
                    "source": r["source"],
                    "offset": r["offset"],
                    "id": r["id"],
                    "created_at": r["created_at"],
                }
                for i, r in enumerate(records)
            ],
        )
    counts = Counter(file for i in train for file in set(records[i]["fix_files"]))
    files = sorted(counts)
    save(folder / "files.json", files)
    save(
        folder / "popularity.json",
        sorted(range(len(files)), key=lambda i: (-counts[files[i]], files[i])),
    )
    with (ROOT / f"results/rq1/time_intervals_full_{compiler}.csv").open() as f:
        lifetimes = {
            r["instance_id"]: float(r["T2_T4_days"])
            for r in csv.DictReader(f)
            if r["T2_T4_days"] and float(r["T2_T4_days"]) >= 0
        }

    def lifetime(i):
        return lifetimes.get(records[i]["id"].removeprefix(compiler + "-"))

    threshold = float(
        np.median([lifetime(i) for i in train if lifetime(i) is not None])
    )
    queries = []
    for i in query:
        r = records[i]
        days = lifetime(i)
        queries.append(
            {
                "row": int(i),
                "report_id": r["id"],
                "truth": r["fix_files"],
                "fuzzer": r["is_fuzzer"],
                "year": datetime.fromtimestamp(r["created_at"], timezone.utc).year,
                "lifetime_days": days,
                "stratum": None
                if days is None
                else ("short" if days < threshold else "long"),
            }
        )
    save(
        folder / "split.json",
        {"train": train.tolist(), "threshold_days": threshold, "queries": queries},
    )
    for method in METHODS:
        for kind in ("base", "full"):
            k, b, a, beta = selected[method + "_" + kind]
            _, report, struct = next(
                channels(cache, compiler, d, train, query, k, b, [method])
            )
            e = Evaluation(d, train, query, report, struct)
            assert e.files == files
            configs = (
                [("base", 0, 0)]
                if kind == "base"
                else [("fingerprint", a, 0), ("component", 0, beta), ("full", a, beta)]
            )
            for name, alpha, prior in configs:
                retrieval, mask = e.retrieve(alpha)
                scores, mask = e.file_scores(retrieval, mask, prior)
                order = np.argsort(
                    -np.where(mask, scores, -np.inf), axis=1, kind="stable"
                )
                ranking = np.where(np.take_along_axis(mask, order, axis=1), order, -1)
                np.savez_compressed(
                    folder / f"{method}_{name}.npz", ranking=ranking.astype(np.int32)
                )
            del e
    print("ranked", folder, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / ".cache/rq4")
    p.add_argument("--output", type=Path, default=RESULTS)
    p.add_argument("--workers", type=int, default=2)
    args = p.parse_args()
    from encode_reports import prepare

    prepare(args.cache)
    tune(args.cache, args.output, args.workers)
    for y, phase in [*((year, "test") for year in YEARS), (2023, "lifecycle")]:
        for compiler in COMPILERS:
            export_rankings(args.cache, args.output, y, phase, compiler)
    from manifest import write_manifest
    from summarize_localization import summarize

    write_manifest(ROOT, args.output)
    summarize(args.output)


if __name__ == "__main__":
    main()
