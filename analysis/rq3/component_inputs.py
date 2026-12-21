"""Compare observed component vocabularies and test-file formats using published RQ3 inputs."""
from collections import Counter, defaultdict
import argparse
import csv
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path, PurePosixPath
import re
import sys

HEADER = re.compile(r"^diff --git a/(.+?) b/(.+?)$")
SOURCE = {".c", ".cc", ".cp", ".cpp", ".cppm", ".cxx", ".c++", ".f", ".for", ".ftn", ".f77", ".f90",
          ".f95", ".f03", ".f08", ".f18"}
NAMES = "LANG_llvm_intr_"
MIN_TARGET = 20


def file_suffixes(patch):
    """Changed test files with a nonempty added line. Preserve extension case."""
    suffix = None
    seen = set()
    for line in patch.split("\n"):
        header = HEADER.match(line)
        if header:
            path = header.group(2)
            suffix = (PurePosixPath(path).suffix or "(none)") if "test" in path.lower() else None
        elif suffix and line.startswith("+") and not line.startswith("+++ ") and line[1:].strip():
            seen.add(suffix)
            suffix = None
    return seen


def csv_rows(path):
    with path.open(encoding="utf-8") as f:
        yield from csv.DictReader(f)


def percentage(count, total):
    return (Decimal(count * 100) / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def save(path, header, records):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(records)


def analyze(root, out):
    sys.path.insert(0, str(root / "analysis"))
    from common.component_keyword_analysis import metadata_components
    rq3 = root / "results/rq3"
    out.mkdir(parents=True, exist_ok=True)
    expected = {r["compiler"].lower(): int(r["total_bugs"]) for r in csv_rows(rq3 / "token_coverage.csv")
                if r["dimension"] == "language_features"}
    targets = {(r["compiler"], r["target"]): int(r["Y"])
               for r in csv_rows(rq3 / "lift_significance/lift_pairs.csv") if r["dimension"] == "lang"}
    formats, components, records, component_tokens = [], [], [], []
    for compiler in ("gcc", "llvm"):
        patches = sorted((root / "data/dataset_patch" / compiler).glob("*.json"))
        last, by_suffix, by_type = {}, Counter(), Counter()
        position = 0
        with (rq3 / f"test_features_{compiler}.jsonl").open(encoding="utf-8") as features:
            for path in patches:
                for bug in json.loads(path.read_text(encoding="utf-8")):
                    position += 1
                    row = json.loads(next(features))
                    iid = bug["instance_id"]
                    if row["instance_id"] != iid:
                        raise ValueError(f"Feature order differs at {compiler} row {position}")
                    suffixes = file_suffixes(bug["test_patch"])
                    types = set()
                    if any(s.lower() in SOURCE for s in suffixes):
                        types.add("C, C++ or Fortran")
                    if ".ll" in suffixes:
                        types.add("LLVM IR (.ll)")
                    if ".mlir" in suffixes:
                        types.add("MLIR (.mlir)")
                    by_type.update(types)
                    by_suffix.update(suffixes)
                    labels = metadata_components(bug, compiler)
                    records.append([compiler, position, iid, json.dumps(sorted(suffixes)), json.dumps(sorted(types)),
                                    json.dumps(labels), False])
                    last[iid] = (len(records) - 1, labels, set(row["lang_tokens"]))
            if next(features, None) is not None or position != expected[compiler]:
                raise ValueError("Coverage denominator differs from published table")
        for name in ("C, C++ or Fortran", "LLVM IR (.ll)", "MLIR (.mlir)"):
            formats.append([compiler, "group", name, by_type[name], position, percentage(by_type[name], position)])
        for suffix, count in sorted(by_suffix.items(), key=lambda x: (-x[1], x[0])):
            formats.append([compiler, "suffix", suffix, count, position, percentage(count, position)])
        names, sizes = defaultdict(set), Counter()
        for idx, labels, lang in last.values():
            records[idx][-1] = True
            for label in labels:
                names[label].update(lang)
                sizes[label] += 1
        if {k: n for k, n in sizes.items() if n >= MIN_TARGET} != {k: n for (c,k),n in targets.items() if c == compiler}:
            raise ValueError("Component assignment counts differ from RQ3")
        for label in sorted(names, key=lambda key: (-sizes[key], key)):
            tokens = names[label]
            keep = {tok for tok in tokens if not tok.startswith(NAMES)}
            components.append([compiler, label, sizes[label], int(sizes[label] >= MIN_TARGET), len(tokens), len(keep)])
            for tok in sorted(tokens):
                component_tokens.append([compiler, label, tok, int(tok in keep)])
    save(out / "test_formats.csv", ["compiler", "basis", "file_type", "patches", "all_patches", "percent"], formats)
    save(out / "component_vocabularies.csv", ["compiler", "component", "reports", "meets_target_threshold",
         "language_vocabulary", "without_normalized_llvm_names"], components)
    save(out / "component_tokens.csv", ["compiler", "component", "token", "retained_without_llvm_names"], component_tokens)
    save(out / "input_rows.csv", ["compiler", "line", "instance_id", "suffixes", "file_types", "components", "last_for_id"], records)
    print("Matched all input rows and component assignments against RQ3.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True, help="Root of the dataset and analysis files")
    p.add_argument("--out", type=Path, required=True, help="Dedicated output directory")
    args = p.parse_args()
    analyze(args.root.resolve(), args.out)
