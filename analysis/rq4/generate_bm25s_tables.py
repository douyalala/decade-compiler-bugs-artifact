#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ANALYSIS_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
PROJECT_DIR = os.path.abspath(
    os.environ.get("DECADE_BUGS_ROOT", os.path.join(ANALYSIS_DIR, ".."))
)
DEFAULT_OUTPUT_DIR = os.path.join(PROJECT_DIR, "results", "rq4")


def pct(value: float) -> str:
    return f"{value * 100:.1f}\\%"


def pct2(value: float) -> str:
    return f"{value * 100:.2f}\\%"


def pp(value: float) -> str:
    return f"{value * 100:+.1f}"


def pp2(value: float) -> str:
    return f"{value * 100:+.2f}"


def rel_gain(full: float, base: float) -> str:
    return f"{((full - base) / base) * 100:+.1f}\\%"


def pval(value: float) -> str:
    if value < 0.001:
        return f"{value:.1e}"
    return f"{value:.3f}"


def load_results(output_dir: str) -> dict:
    path = os.path.join(output_dir, "bm25s_results.json")
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path) as fh:
        return json.load(fh)


def metric(results: dict, compiler: str, label: str, name: str) -> float:
    return results["compilers"][compiler]["experiments"][label]["metrics"][name]


def group_metric(results: dict, compiler: str, label: str, group: str, name: str) -> float:
    return results["compilers"][compiler]["experiments"][label]["fuzzer_user"][group][name]


def group_count(results: dict, compiler: str, label: str, group: str) -> int:
    return int(results["compilers"][compiler]["experiments"][label]["fuzzer_user"][group]["count"])


def sig(results: dict, compiler: str, name: str) -> dict:
    return results["compilers"][compiler]["significance"][name]


def render_selfcheck(results: dict) -> str:
    protocol = results["protocol"].replace("strict ", "")
    lines = [
        "% Data source: results/rq4/bm25s_results.json",
        f"% Protocol: {protocol}",
        f"% Selected alpha={results['tuning']['selected']['alpha']} beta={results['tuning']['selected']['beta']}",
    ]
    for compiler in ["gcc", "llvm"]:
        data = results["compilers"][compiler]["data"]
        sanitizer = data["sanitizer"]
        lines.append(
            f"% {compiler}: train={data['train']} test={data['test']} "
            f"struct_nonempty_train={data['struct_nonempty_train']} "
            f"struct_nonempty_test={data['struct_nonempty_test']} "
            f"pre_diff={sanitizer['records_with_diff_marker']} "
            f"post_diff={sanitizer['post_records_with_diff_marker']} "
            f"pre_test_path={sanitizer['records_with_test_path']} "
            f"post_test_path={sanitizer['post_records_with_test_path']}"
        )
    return "\n".join(lines)


def render_main(results: dict) -> str:
    rows = []
    labels = [
        ("BM25s", "BM25 report only"),
        ("BM25s+Struct+Prior", "Full configuration"),
    ]
    for label, display in labels:
        rows.append(
            f"{display} & "
            f"{pct2(metric(results, 'gcc', label, 'File@1'))} & "
            f"{pct2(metric(results, 'gcc', label, 'File@5'))} & "
            f"{pct2(metric(results, 'gcc', label, 'File@10'))} & "
            f"{pct2(metric(results, 'llvm', label, 'File@1'))} & "
            f"{pct2(metric(results, 'llvm', label, 'File@5'))} & "
            f"{pct2(metric(results, 'llvm', label, 'File@10'))} \\\\"
        )
    gcc_base = [metric(results, "gcc", "BM25s", name) for name in ["File@1", "File@5", "File@10"]]
    gcc_full = [metric(results, "gcc", "BM25s+Struct+Prior", name) for name in ["File@1", "File@5", "File@10"]]
    llvm_base = [metric(results, "llvm", "BM25s", name) for name in ["File@1", "File@5", "File@10"]]
    llvm_full = [metric(results, "llvm", "BM25s+Struct+Prior", name) for name in ["File@1", "File@5", "File@10"]]
    rows.append(
        "\\textbf{Absolute gain (pp)} & "
        + " & ".join(pp2(full - base) for full, base in zip(gcc_full, gcc_base))
        + " & "
        + " & ".join(pp2(full - base) for full, base in zip(llvm_full, llvm_base))
        + " \\\\"
    )
    rows.append(
        "\\textbf{Relative gain} & "
        + " & ".join(rel_gain(full, base) for full, base in zip(gcc_full, gcc_base))
        + " & "
        + " & ".join(rel_gain(full, base) for full, base in zip(llvm_full, llvm_base))
        + " \\\\"
    )
    return "\n".join(
        [
            "\\begin{table}[htpb]",
            "\\centering",
            "\\small",
            "\\caption{BM25 file-level localization results.}",
            "\\label{tab:fl-bm25-main}",
            "\\begin{tabular}{l|ccc|ccc}",
            "\\hline",
            "& \\multicolumn{3}{c|}{\\textbf{GCC}} & \\multicolumn{3}{c}{\\textbf{LLVM}} \\\\",
            "\\textbf{Configuration} & \\textbf{Top-1} & \\textbf{Top-5} & \\textbf{Top-10} & \\textbf{Top-1} & \\textbf{Top-5} & \\textbf{Top-10} \\\\",
            "\\hline",
            *rows,
            "\\hline",
            "\\end{tabular}",
            "\\end{table}",
        ]
    )


def render_ablation(results: dict) -> str:
    rows = []
    labels = [
        ("BM25s", "BM25 report only"),
        ("BM25s+Struct", "BM25 + report fingerprint"),
        ("BM25s+Prior", "BM25 + component/file channel"),
        ("BM25s+Struct+Prior", "Full configuration"),
    ]
    gcc_base = metric(results, "gcc", "BM25s", "File@5")
    llvm_base = metric(results, "llvm", "BM25s", "File@5")
    for label, display in labels:
        g = metric(results, "gcc", label, "File@5")
        l = metric(results, "llvm", label, "File@5")
        rows.append(f"{display} & {pct(g)} & {pp(g - gcc_base)} & {pct(l)} & {pp(l - llvm_base)} \\\\")
    return "\n".join(
        [
            "\\begin{table}[htpb]",
            "\\centering",
            "\\small",
            "\\caption{BM25 ablation on Top-5.}",
            "\\label{tab:fl-bm25-ablation}",
            "\\begin{tabular}{l|cc|cc}",
            "\\hline",
            "& \\multicolumn{2}{c|}{\\textbf{GCC}} & \\multicolumn{2}{c}{\\textbf{LLVM}} \\\\",
            "\\textbf{Configuration} & \\textbf{Top-5} & \\textbf{$\\Delta$} & \\textbf{Top-5} & \\textbf{$\\Delta$} \\\\",
            "\\hline",
            *rows,
            "\\hline",
            "\\end{tabular}",
            "\\end{table}",
        ]
    )


def render_fuzzer_user(results: dict) -> str:
    rows = []
    for compiler in ["gcc", "llvm"]:
        compiler_name = compiler.upper()
        for group, display in [
            ("fuzzer-found", "Fuzzer-found"),
            ("non-fuzzer-marked", "Non-fuzzer-marked"),
        ]:
            n = group_count(results, compiler, "BM25s", group)
            base = group_metric(results, compiler, "BM25s", group, "File@5")
            full = group_metric(results, compiler, "BM25s+Struct+Prior", group, "File@5")
            rows.append(f"{compiler_name} & {display} & {n:,} & {pct(base)} & {pct(full)} & {pp(full - base)} \\\\")
    return "\n".join(
        [
            "\\begin{table}[htpb]",
            "\\centering",
            "\\small",
            "\\caption{Top-5 localization by discovery channel.}",
            "\\label{tab:fl-bm25-fuzzer-user}",
            "\\begin{tabular}{ll|rccc}",
            "\\hline",
            "\\textbf{Compiler} & \\textbf{Group} & \\textbf{$N$} & \\textbf{BM25 Top-5} & \\textbf{Full Top-5} & \\textbf{$\\Delta$} \\\\",
            "\\hline",
            *rows,
            "\\hline",
            "\\end{tabular}",
            "\\end{table}",
        ]
    )


def render_significance(results: dict) -> str:
    rows = []
    labels = [
        ("BM25s+Struct vs BM25s", "BM25 + fingerprint vs. BM25"),
        ("BM25s+Prior vs BM25s", "BM25 + component/file vs. BM25"),
        ("BM25s+Struct+Prior vs BM25s", "Full vs. BM25"),
        ("Full vs Component/File", "Full vs. Component/file"),
    ]
    for key, display in labels:
        g = sig(results, "gcc", key)
        l = sig(results, "llvm", key)
        rows.append(
            f"{display} & {pp(g['delta_pp'] / 100)} & {pval(g['p'])} & "
            f"{pp(l['delta_pp'] / 100)} & {pval(l['p'])} \\\\"
        )
    return "\n".join(
        [
            "\\begin{table}[htpb]",
            "\\centering",
            "\\small",
            "\\caption{Paired McNemar tests on Top-5.}",
            "\\label{tab:fl-bm25-significance}",
            "\\begin{tabular}{l|cc|cc}",
            "\\hline",
            "& \\multicolumn{2}{c|}{\\textbf{GCC}} & \\multicolumn{2}{c}{\\textbf{LLVM}} \\\\",
            "\\textbf{Comparison} & \\textbf{$\\Delta$} & \\textbf{$p$} & \\textbf{$\\Delta$} & \\textbf{$p$} \\\\",
            "\\hline",
            *rows,
            "\\hline",
            "\\end{tabular}",
            "\\end{table}",
        ]
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--output-file",
        default=None,
        help="Write tables to this file. Defaults to <output-dir>/bm25s_tables.tex.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_file = args.output_file or os.path.join(args.output_dir, "bm25s_tables.tex")
    results = load_results(args.output_dir)
    blocks = [
        render_selfcheck(results),
        "",
        render_main(results),
        "",
        render_ablation(results),
        "",
        render_fuzzer_user(results),
        "",
        render_significance(results),
    ]
    text = "\n".join(blocks) + "\n"
    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    with open(output_file, "w") as fh:
        fh.write(text)
    sys.stdout.write(f"wrote {output_file}\n")


if __name__ == "__main__":
    main()
