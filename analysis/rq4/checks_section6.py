#!/usr/bin/env python3
"""Recompute the section-6 checks the manuscript quotes.

Two families of numbers:

* how often the structured report carries tokens, by lifetime stratum,
  split by fuzzer-found / non-fuzzer-marked / single-file fixes;
* paired sign tests between two retrieval configurations, with the exact
  binomial p-value over the reports where the two disagree.

Everything is derived from ``results/rq4``: the lifecycle queries, the
per-report structured text from the same builder the retriever uses, and the
per-report ranks in ``outcomes.csv.gz``. No intermediate cache is read.

    python3 analysis/rq4/checks_section6.py
"""
import csv
import gzip
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import numpy as np  # noqa: E402
from scipy.stats import binomtest  # noqa: E402
from common.paths import RESULTS_ROOT, result_dir  # noqa: E402
from rq4.localization_data import prepare_records  # noqa: E402

RQ4 = RESULTS_ROOT / "rq4"
LIFECYCLE = RQ4 / "lifecycle" / "llvm"
OUT = result_dir("rq4") / "checks"
GROUPS = {"all": lambda query: True,
          "unmarked": lambda query: not query["fuzzer"],
          "single_file": lambda query: len(set(query["truth"])) == 1}
STRATA = ("short", "long")
METHODS = ("bm25", "bge", "hybrid")
CONTRASTS = (("base", "component"), ("base", "fingerprint"),
             ("component", "full"), ("fingerprint", "full"))


def lifetime_blocks():
    """Token coverage of the structured report text, per stratum."""
    queries = json.loads((LIFECYCLE / "split.json").read_text())["queries"]
    records, _, struct_texts, _ = prepare_records("llvm")
    order = sorted(queries, key=lambda query: int(query["row"]))
    for query in order:
        if records[int(query["row"])]["id"] != query["report_id"]:
            raise ValueError(f"row {query['row']} is {records[int(query['row'])]['id']}, "
                             f"split.json says {query['report_id']}")
    blocks = {}
    for name, include in GROUPS.items():
        for stratum in STRATA:
            counts = [len(struct_texts[int(query["row"])].split()) for query in queries
                      if query["stratum"] == stratum and include(query)]
            if not counts:
                raise ValueError(f"{name}_{stratum}: no queries")
            nonempty = sum(1 for count in counts if count)
            blocks[f"{name}_{stratum}"] = dict(n=len(counts), nonempty=nonempty,
                                               percent=100 * nonempty / len(counts),
                                               median=float(statistics.median(counts)))
    return blocks


def ranked(rows, method):
    ranks = {row["row"]: int(float(row["File@5"])) for row in rows
             if row["method"] == method}
    if not ranks:
        raise ValueError(f"{method}: no rows in outcomes.csv.gz")
    return ranks


def paired_tests():
    """Sign test over the reports where the two configurations differ."""
    results = {}
    for compiler in ("gcc", "llvm"):
        with gzip.open(RQ4 / "2024" / compiler / "outcomes.csv.gz", "rt") as stream:
            rows = list(csv.DictReader(stream))
        for method in METHODS:
            for left_name, right_name in CONTRASTS:
                left = ranked(rows, f"{method}_{left_name}")
                right = ranked(rows, f"{method}_{right_name}")
                if left.keys() != right.keys():
                    raise ValueError(f"{compiler} {method}: {left_name} and {right_name} "
                                     "cover different reports")
                better = sum(1 for key, value in left.items() if right[key] > value)
                worse = sum(1 for key, value in left.items() if right[key] < value)
                results[f"{compiler}_{method}_{left_name}_{right_name}"] = dict(
                    better=better, worse=worse,
                    p=float(binomtest(better, better + worse).pvalue) if better + worse else 1.0)
    return results


def ranked_example():
    """Rank of the target file in the LLVM lifecycle example."""
    import csv
    import numpy as np

    folder = OUT.parent / "lifecycle" / "llvm"
    queries = json.loads((folder / "split.json").read_text())["queries"]
    index, = (i for i, q in enumerate(queries) if q["report_id"] == "llvm-issue-122691")
    target = "llvm/lib/Transforms/Vectorize/SLPVectorizer.cpp"
    file_index = json.loads((folder / "files.json").read_text()).index(target)
    with (OUT / "example122691.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("method", "query_index", "file_index", "rank"))
        for method in ("bm25_base", "bm25_full"):
            with np.load(folder / f"{method}.npz") as ranks:
                hits = np.flatnonzero(ranks["ranking"][index] == file_index)
            writer.writerow((method, index, file_index, int(hits[0]) + 1 if hits.size else "absent"))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ranked_example()
    checks = dict(lifetime_blocks(), **paired_tests())
    (OUT / "section6.json").write_text(json.dumps(checks, indent=2) + "\n")
    for name in sorted(checks):
        entry = checks[name]
        if "percent" in entry:
            print(f"{name:20s} n={entry['n']:5d} nonempty={entry['nonempty']:5d} "
                  f"{entry['percent']:.2f}% median={entry['median']:g}")
        else:
            print(f"{name:32s} better={entry['better']:4d} worse={entry['worse']:4d} "
                  f"p={entry['p']:.6g}")
    print(f"-> {OUT / 'section6.json'}")


if __name__ == "__main__":
    main()
