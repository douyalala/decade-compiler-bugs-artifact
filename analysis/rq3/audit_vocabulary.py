"""Audit the existing RQ3 token files without extracting features or fitting statistics."""
import argparse
import ast
import csv
import json
from collections import Counter
from pathlib import Path

FIELDS = {"compiler_options": "opt_tokens", "language_features": "lang_tokens",
          "test_oracles": "oracle_tokens"}
PREFIXES = {
    "LANG_llvm_intr_": "Normalized @llvm.* names",
    "OP_": "IR opcodes",
    "ATTR_": "IR attributes",
    "ATTRKV_": "Attribute keys and key-value pairs",
    "CCONV_": "Calling conventions",
    "TYPE_": "IR types",
    "MD_": "Named metadata",
    "DIALECT_": "MLIR dialects in test text",
}


def dictionary_keys(module, name):
    """Read the extractor's dictionary without importing or running the extractor."""
    for node in ast.parse(module.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return {ast.literal_eval(k) for k in node.value.keys}
    raise ValueError(f"Missing mapping {name} in {module}")


def rules(root):
    folder = root / "analysis/common/fingerprint"
    gcc = folder / "gcc_structured_features.py"
    llvm = folder / "llvm_structured_features.py"
    shared = {"LANG_" + k for k in dictionary_keys(gcc, "_LANG_KEYWORDS")}
    suffix = dictionary_keys(llvm, "_DIALECT_MARKERS")
    text = dictionary_keys(llvm, "_CODE_LANG_MARKERS")
    # If more than one rule produces a name, count it once in the shared vocabulary.
    families = {k: "Additional language markers in test text" for k in text}
    families.update({k: "Shared language constructs" for k in shared})
    families.update({k: "File formats from extensions" for k in suffix})
    return shared, suffix, families


def family(token, names):
    if token in names:
        return names[token]
    matches = [label for prefix, label in PREFIXES.items() if token.startswith(prefix)]
    if len(matches) != 1:
        raise ValueError(f"Unexpected language token {token}")
    return matches[0]


def write_csv(path, header, rows):
    with path.open("w", newline="", encoding="utf-8") as fp:
        writer = csv.writer(fp, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def audit(root, out):
    rq3 = root / "results/rq3"
    if rq3.resolve() == out.resolve():
        raise ValueError("Use a dedicated output directory.")
    out.mkdir(parents=True, exist_ok=True)
    shared, suffix, families = rules(root)
    vocab = json.loads((rq3 / "token_vocabulary_complete.json").read_text(encoding="utf-8"))
    with (rq3 / "token_coverage.csv").open(encoding="utf-8") as fp:
        coverage = {(r["compiler"], r["dimension"]): r for r in csv.DictReader(fp)}
    tokens, groups, records, checks = [], [], [], []
    for project in ("GCC", "LLVM"):
        slug = project.lower()
        counts = {dim: Counter() for dim in FIELDS}
        present = Counter()
        feature_file = rq3 / f"test_features_{slug}.jsonl"
        with feature_file.open(encoding="utf-8") as fp:
            for line, raw in enumerate(fp, 1):
                row = json.loads(raw)
                suite = []
                for dim, field in FIELDS.items():
                    items = set(row[field])
                    suite.extend(t for t in items if t.startswith("SUITE_"))
                    counts[dim].update(items)
                    present[dim] += bool(items)
                langs = set(row["lang_tokens"])
                records.append([project, line, row["instance_id"], " ".join(sorted(suite)),
                                " ".join(sorted(langs & suffix)),
                                " ".join(sorted(t for t in langs if t.startswith("DIALECT_")))])
                if suite:
                    raise ValueError(f"Directory token in {feature_file}:{line}: {suite}")
        for dim, freq in counts.items():
            ref = coverage[project, dim]
            complete = vocab[project][dim]
            expected = {r["token"]: r["bug_count"] for r in complete}
            if len(expected) != len(complete) or dict(freq) != expected:
                raise ValueError(f"{project} {dim}: inconsistent token frequencies")
            if (line, present[dim], len(freq)) != tuple(int(ref[k]) for k in ("total_bugs", "coverage_bugs", "vocab_size")):
                raise ValueError(f"{project} {dim}: coverage file mismatch")
            checks.append([project, dim, line, present[dim], len(freq), "absent"])
        lang = counts["language_features"]
        if project == "GCC" and set(lang) != shared:
            raise ValueError("GCC language vocabulary differs from the fixed rule inventory")
        grouped = Counter()
        for token, freq in sorted(lang.items()):
            kind = family(token, families)
            grouped[kind] += 1
            tokens.append([project, kind, token, freq])
        for kind, size in sorted(grouped.items(), key=lambda x: (-x[1], x[0])):
            groups.append([project, kind, size])
        print(project, len(lang), dict(grouped))
    write_csv(out / "language_tokens.csv", ["compiler", "family", "token", "feature_rows"], tokens)
    write_csv(out / "language_families.csv", ["compiler", "family", "distinct_tokens"], groups)
    write_csv(out / "coverage_checks.csv", ["compiler", "dimension", "rows", "nonempty", "vocabulary", "suite_tokens"], checks)
    write_csv(out / "feature_checks.csv", ["compiler", "line", "instance_id", "suite_tokens", "format_tokens", "dialect_tokens"], records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Root with analysis/ and results/rq3/")
    parser.add_argument("--out", type=Path, required=True, help="Dedicated directory for the audit tables")
    args = parser.parse_args()
    audit(args.root, args.out)
