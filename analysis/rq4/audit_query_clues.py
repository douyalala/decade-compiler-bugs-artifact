"""Audit explicit fix-file names in the main RQ4 queries using the saved rankings."""

import argparse
import csv
import json
import os
import random
import re
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

if __name__ == "__main__":
    for variable in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
        os.environ[variable] = "1"

import numpy as np

import localization_data as data

RESULTS = Path(data.DEFAULT_OUTPUT_DIR)
OUTPUT = RESULTS / "query_audit"
METHODS = ("bm25", "bge", "hybrid")
SEED = 20261218


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_lines(path, rows):
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def percent(count, total):
    if not total:
        return "NA"
    return str((Decimal(100 * count) / total).quantize(Decimal(".01"), ROUND_HALF_UP))


def path_index(compiler, records):
    """Index complete paths, directory suffixes and basenames within each project."""
    paths = {f for row in records for f in row["fix_files"]}
    aliases = {}
    if compiler == "gcc":
        # Reuse only .c/.cc pairs observed before GCC path normalization.
        for shard in sorted((Path(data.DATASET_DIR) / "dataset_patch/gcc").glob("*.json")):
            for item in read(shard):
                if len(item.get("problem_statement") or "") < 100:
                    continue
                for path in data.extract_fix_files(item.get("fix_patch", ""), True, False):
                    if path.endswith(".c") and path + "c" in paths:
                        aliases[path] = path + "c"
    index = defaultdict(set)
    for path in paths | set(aliases):
        parts = path.split("/")
        for i in range(len(parts)):
            index["/".join(parts[i:])].add(aliases.get(path, path))
    return index, aliases


def find_names(text, truth, index, aliases):
    """Return each matched target with its strongest text match and ambiguity flag."""
    names = {f.split("/")[-1] for f in truth}
    for f in truth:
        if f.endswith(".cc") and aliases.get(f[:-1]) == f:
            names.add(f[:-1].split("/")[-1])
    terms = "|".join(map(re.escape, sorted(names)))
    pattern = r"(?<![\w.+-])(?:" + terms + r")(?![\w+-]|\.[\w.+-]|[\\/])"
    matches = {}
    for match in re.finditer(pattern, text):
        left = text[max(0, match.start() - 600):match.start()].replace("\\", "/")
        prefix = re.search(r"(?:[\w.+-]+/)*$", left)[0]
        name = match[0]
        if "." not in name and not prefix:
            # An ordinary identifier such as std::set need not denote a header.
            right = text[match.end():match.end() + 1]
            if not ((left.endswith("<") and right == ">") or
                    (re.search(r'#\s*include\s*"$', left) and right == '"')):
                continue
        parts = (prefix + name).split("/")
        suffix = name
        for i in range(len(parts) - 1):
            candidate = "/".join(parts[i:])
            if candidate in index:
                suffix = candidate
                break
        for target in sorted(set(truth) & index[name] & index[suffix]):
            path_match = "/" in suffix and (
                index[suffix] == {target} or aliases.get(suffix, suffix) == target
            )
            if target not in matches or path_match:
                matches[target] = {
                    "match": "A" if path_match else "B",
                    "suffix": suffix,
                    "ambiguous_basename": len(index[name]) > 1,
                }
    return matches


def screen(compiler, records, split):
    folder = RESULTS / "2024" / compiler
    files = read(folder / "files.json")
    index, aliases = path_index(compiler, records)
    rows = []
    for q in split["queries"]:
        record = records[q["row"]]
        assert (record["id"], record["fix_files"]) == (q["report_id"], q["truth"])
        text = data.sanitize_report_text(record["query_text"])[0]
        matches = find_names(text, q["truth"], index, aliases)
        rows.append({
            "compiler": compiler,
            "row": q["row"],
            "id": q["report_id"],
            "group": min((m["match"] for m in matches.values()), default="C"),
            "target_filename_present": bool(matches),
            "matched_files": matches,
            "first_hit_at_5": {},
        })
    for method in METHODS:
        for kind in ("base", "full"):
            key = method + "_" + kind
            with np.load(folder / (key + ".npz")) as archive:
                top = archive["ranking"][:, :5]
            for row, q, ranking in zip(rows, split["queries"], top, strict=True):
                row["first_hit_at_5"][key] = next(
                    (j for j, i in enumerate(ranking, 1) if i >= 0 and files[i] in q["truth"]),
                    None,
                )
                if kind == "full":
                    row.setdefault("explicit_hits", {})[method] = [
                        files[i] for i in ranking if i >= 0 and files[i] in row["matched_files"]
                        and (row["matched_files"][files[i]]["match"] == "A"
                             or not row["matched_files"][files[i]]["ambiguous_basename"])
                    ]
    return rows


def summarize(compiler, rows):
    for method in METHODS:
        for group in ("A", "B", "C", "all"):
            hits = [r["first_hit_at_5"] for r in rows if group == "all" or r["group"] == group]
            n = len(hits)
            base = [bool(h[method + "_base"]) for h in hits]
            full = [bool(h[method + "_full"]) for h in hits]
            gain = sum(f and not b for b, f in zip(base, full))
            loss = sum(b and not f for b, f in zip(base, full))
            yield dict(compiler=compiler, method=method, group=group, n=n,
                       share=percent(n, len(rows)), base=sum(base), base_pct=percent(sum(base), n),
                       full=sum(full), full_pct=percent(sum(full), n), gain=gain, loss=loss,
                       pp=percent(gain - loss, n))


def sample(rows, rng):
    """One new hit with an explicit hit-file match and one group C hit per method."""
    used = set()
    for method in METHODS:
        key = method + "_full"
        pool = [r for r in rows if r["first_hit_at_5"][key]
                and not r["first_hit_at_5"][method + "_base"]]
        rng.shuffle(pool)
        pool.sort(key=lambda r: r["first_hit_at_5"][key])
        for explicit in (True, False):
            chosen = next(r for r in pool if r["id"] not in used and (
                r["explicit_hits"][method] if explicit else r["group"] == "C"
            ))
            used.add(chosen["id"])
            yield method, chosen


def report(records, row):
    record = records[row]
    return dict(id=record["id"], row=row, text=data.sanitize_report_text(record["query_text"])[0])


def case(records, train, method, query, neighbor_rows):
    """Join the positive Full votes to their original training rows."""
    target = query["row"]
    truth = records[target]["fix_files"]
    voters = []
    assert len(neighbor_rows) == len(set(neighbor_rows)) <= 10
    for rank, i in enumerate(neighbor_rows, 1):
        assert i in train
        supported = sorted(set(truth) & set(records[i]["fix_files"]))
        if supported:
            voters.append(dict(**report(records, i), rank=rank, supported_files=supported))
    assert voters
    present = query["target_filename_present"]
    explanation = (
        "The target file name comes from the report text itself."
        if present else "No target file name was detected in the cleaned query text."
    )
    return dict(compiler=query["compiler"], method=method, target_report=report(records, target),
                fix_files=truth, voting_reports=voters, target_filename_present=present,
                explanation=explanation)


def recover_neighbors(cache, compiler, train, selected):
    """Reconstruct only the sampled report rankings with the original cached vectors."""
    from file_ranking import CFG
    from localize import channels

    prepared = data.prepare_compiler(compiler)
    params = read(RESULTS / "validation/selected-2024.json")
    result = {}
    for method in METHODS:
        k, b, alpha, _ = params[method + "_full"]
        query = np.asarray([q["row"] for m, q in selected if m == method])
        _, report, fingerprint = next(channels(
            cache, compiler, prepared, train, query, k, b, [method]
        ))
        report = data.normalize_score_rows(report)
        scores = (report + alpha * data.normalize_score_rows(fingerprint)) / (1 + alpha)
        missing = ~prepared["has_struct"][query]
        scores[missing] = report[missing]
        result[method] = {}
        for i, row in zip(query, scores, strict=True):
            top = data.top_indices(row, CFG["top_neighbors"])
            result[method][str(i)] = [int(train[j]) for j in top if row[j] > 0]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--vectors", type=Path, help="Rebuild the sampled neighbors from cached vectors")
    args = parser.parse_args()
    neighbors = {} if args.vectors else read(OUTPUT / "full_neighbors.json")
    rng = random.Random(SEED)
    queries, summary, cases = [], [], []
    for compiler in ("gcc", "llvm"):
        records = data.load_records(compiler)
        manifest = read(RESULTS / "inputs" / (compiler + ".json"))
        for row, (record, stored) in enumerate(zip(records, manifest, strict=True)):
            assert stored["row"] == row
            assert all(stored[k] == record[k] for k in ("source", "offset", "id"))
        split = read(RESULTS / "2024" / compiler / "split.json")
        train = set(split["train"])
        rows = screen(compiler, records, split)
        queries.extend(rows)
        summary.extend(summarize(compiler, rows))
        selected = list(sample(rows, rng))
        if args.vectors:
            neighbors[compiler] = recover_neighbors(
                args.vectors, compiler, np.asarray(split["train"]), selected
            )
        for method, query in selected:
            ids = neighbors[compiler][method][str(query["row"])]
            cases.append(case(records, train, method, query, ids))
    args.output.mkdir(exist_ok=True, parents=True)
    if args.vectors or args.output.resolve() != OUTPUT.resolve():
        (args.output / "full_neighbors.json").write_text(
            json.dumps(neighbors, indent=2) + "\n", encoding="utf-8"
        )
    write_lines(args.output / "queries.jsonl", queries)
    write_lines(args.output / "cases.jsonl", cases)
    with (args.output / "summary.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=summary[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(summary)
    print(f"Audited {len(queries)} queries and exported {len(cases)} cases.")


if __name__ == "__main__":
    main()
