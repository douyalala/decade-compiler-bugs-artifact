"""Reproduce RQ3 enrichment tests from the published test features and labels."""

import csv
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.component_keyword_analysis import metadata_components
from common.paths import GCC_PATCH_DIR, LLVM_PATCH_DIR, result_dir
from common.symptom_outcomes import get_keyword_category_gcc, get_keyword_category_llvm
from rq3.lift_exact import by, upper_tail

MIN_MARGIN = 20
MIN_CO_OCCURRENCES = 5
FDR = Decimal("0.05")
DIMENSIONS = {"options": "opt_tokens", "lang": "lang_tokens", "oracles": "oracle_tokens"}


def reports(project, patch_dir, features_path):
    """Follow compute_lift.py's shard order and last-record-per-ID convention."""
    symptom = get_keyword_category_gcc if project == "gcc" else get_keyword_category_llvm
    labels = {}
    for path in sorted(patch_dir.glob("*.json")):
        with path.open(encoding="utf-8") as fp:
            for bug in json.load(fp):
                labels[bug["instance_id"]] = (metadata_components(bug, project), symptom(bug))
    features = {}
    with features_path.open(encoding="utf-8") as fp:
        for line in fp:
            row = json.loads(line)
            features[row["instance_id"]] = row
    if not labels or labels.keys() != features.keys():
        raise ValueError(f"{project}: patch and token IDs do not match")
    return [(features[i], *labels[i]) for i in features]


def candidates(project, dimension, events):
    """Count original assignment-level lifts and report-level test margins."""
    sizes = Counter()
    tokens = defaultdict(Counter)
    targets = defaultdict(Counter)
    joint = defaultdict(Counter)
    for features, components, symptom in events:
        labels = [symptom] if dimension == "oracles" else components
        k = len(labels)
        if not k:
            continue
        xs = set(features[DIMENSIONS[dimension]])
        sizes[k] += 1
        tokens[k].update(xs)
        targets[k].update(labels)
        joint[k].update(product(xs, labels))

    # One report with k distinct labels contributes k assignments but can
    # carry any particular target at most once. Keep all labels when forming k.
    layers = sorted(sizes)
    n = sum(k * sizes[k] for k in layers)
    x_counts = Counter()
    y_counts = Counter()
    for k in layers:
        x_counts.update({x: k * count for x, count in tokens[k].items()})
        y_counts.update(targets[k])
    xs = sorted(x for x, count in x_counts.items() if count >= MIN_MARGIN)
    ys = sorted(y for y, count in y_counts.items() if count >= MIN_MARGIN)
    for token, target in product(xs, ys):
        strata = [(k, sizes[k], tokens[k][token], targets[k][target], joint[k][token, target])
                  for k in layers]
        x, y = x_counts[token], y_counts[target]
        c = sum(layer[-1] for layer in strata)
        yield dict(compiler=project, dimension=dimension, token=token, target=target,
                   N=n, X=x, Y=y, C=c, lift=Decimal(c * n) / (x * y),
                   display=int(c >= MIN_CO_OCCURRENCES), positive=int(c * n > x * y),
                   strata=json.dumps(strata, separators=(",", ":")), p=upper_tail(strata))


def summarize(groups):
    for (project, dim), rows in groups.items():
        eligible = [r for r in rows if r["display"]]
        if not eligible:
            raise ValueError(f"No eligible maximum for {project} {dim}")
        # Select by the original effect size, never by the p-value.
        top = max(eligible, key=lambda r: Fraction(r["C"] * r["N"], r["X"] * r["Y"]))
        positive = [r for r in eligible if r["positive"]]
        counts = dict(tokens=len({r["token"] for r in rows}), targets=len({r["target"] for r in rows}))
        summary = dict(compiler=project, dimension=dim, **counts, tests=len(rows),
                       display=len(eligible), display_positive=len(positive),
                       display_positive_pass=sum(r["pass_by"] for r in positive),
                       all_pass=sum(r["pass_by"] for r in rows))
        maximum = dict(**top, **counts, paper_max=top["lift"].quantize(Decimal(".01"), rounding=ROUND_HALF_UP),
                       paper_p_by=format(top["p_by"], ".2E"))
        yield summary, maximum


def examples(rows):
    """Match the tutorial and the result examples by name, independently of significance."""
    rules = json.loads(Path(__file__).with_name("lift_examples.json").read_text(encoding="utf-8"))
    index = {(r["compiler"], r["dimension"], r["token"], r["target"]): r for r in rows}
    for category, project, dim, token, target in rules["pairs"]:
        role = "illustration" if category == "tutorial" else "association"
        yield dict(category=category, role=role, **index[project, dim, token, target])
    for backend, triples in rules["backends"].items():
        for arch in triples:
            key = ("llvm", "options", "OPT_mtriple_" + arch, "backend:" + backend)
            yield dict(category="target-triple", role="association", **index[key])
    for r in rows:
        token, target = r["token"], r["target"]
        if (r["compiler"] == "llvm" and r["dimension"] == "lang"
                and token.startswith("LANG_llvm_intr_coro_") and target == "coroutines"):
            yield dict(category="coroutine", role="association", **r)
        if r["dimension"] != "oracles":
            continue
        if token.startswith("PASS_") and target == "Misoptimization":
            role = "association" if token in rules["named_passes"] else "other_pass"
            yield dict(category="pass", role=role, **r)
        if token in rules["diagnostic_expectations"] and target == "Diagnostic":
            yield dict(category="diagnostic", role="association", **r)


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    rq3 = result_dir("rq3")
    output = rq3 / "lift_significance"
    groups = {}
    with localcontext() as ctx:
        ctx.prec = 60
        for project, directory in [("gcc", GCC_PATCH_DIR), ("llvm", LLVM_PATCH_DIR)]:
            events = reports(project, directory, rq3 / f"test_features_{project}.jsonl")
            for dim in DIMENSIONS:
                groups[project, dim] = list(candidates(project, dim, events))

        # One family across both compilers and all dimensions, including zero overlaps.
        rows = [r for group in groups.values() for r in group]
        for row, adjusted in zip(rows, by([r["p"] for r in rows]), strict=True):
            row.update(p_by=adjusted, pass_by=int(adjusted <= FDR))
        summary, maxima = zip(*summarize(groups))
        selected = list(examples(rows))
    output.mkdir(exist_ok=True)
    write_csv(output / "lift_pairs.csv", rows)
    write_csv(output / "lift_maxima.csv", maxima)
    write_csv(output / "lift_summary.csv", summary)
    write_csv(output / "lift_examples.csv", selected)
    print(f"Tested {len(rows)} pairs in one family. Results: {output}")


if __name__ == "__main__":
    main()
