#!/usr/bin/env python3
# Count files, changed lines, and function-level modification units in each
# Dataset-Patch fix. Function units are derived from two diff signals:
#   1. Hunk header "@@ -a,b +c,d @@ CONTEXT": the CONTEXT part, when present,
#      identifies the enclosing function when available.
#   2. When CONTEXT is empty, such as for data files or top-level declarations,
#      we count the hunk itself as one modification unit.
#
# All counts are derived from the unified diff without repository checkout.

import json, glob, os, re, sys, csv
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from common.paths import GCC_PATCH_DIR, LLVM_PATCH_DIR, result_dir  # noqa: E402

GCC_DIR = str(GCC_PATCH_DIR)
LLVM_DIR = str(LLVM_PATCH_DIR)
OUT = str(result_dir('rq1'))
os.makedirs(OUT, exist_ok=True)


DIFF_FILE_RE = re.compile(r'^diff --git a/(.+?) b/(.+)$')
HUNK_RE = re.compile(r'^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@(?: (.*))?$')

CODE_EXT = ('.c', '.h', '.cc', '.cpp', '.cxx', '.hpp', '.hxx', '.hh', '.C',
            '.tcc', '.ipp', '.inl')

# Extract identifier from "@@ ... @@ CONTEXT" line. CONTEXT can be things
# like: "void foo(int x) {", "namespace n {", "static int bar() {",
# "class Foo::method(", "template <> foo::bar() {", etc.
# We take the last identifier that looks like a function name -- the token
# immediately preceding "(" is the strongest signal.
FUNC_NAME_RE = re.compile(r'([A-Za-z_~][A-Za-z0-9_]*(?:::[A-Za-z_~][A-Za-z0-9_]*)*)\s*\(')


def load_all(directory):
    out = []
    for f in sorted(glob.glob(os.path.join(directory, '*.json'))):
        out.extend(json.load(open(f)))
    return out


def extract_func_from_hunk_context(ctx):
    """Best-effort: pick the last identifier immediately preceding '('."""
    if not ctx:
        return None
    # Rightmost match wins (the innermost enclosing function).
    m = None
    for mm in FUNC_NAME_RE.finditer(ctx):
        m = mm
    if m:
        return m.group(1)
    # Fallback: use the raw context string (some non-C files still have
    # meaningful section headers, e.g. .td, .py).
    stripped = ctx.strip().rstrip('{ ,')
    return stripped or None


def analyze_patch(patch_text):
    """Return dict of counts for one fix_patch."""
    if not patch_text:
        return {'files_modified': 0, 'functions_modified': 0,
                'lines_modified': 0, 'lines_added': 0, 'lines_deleted': 0,
                'hunks': 0, 'code_files_modified': 0}

    files = set()
    code_files = set()
    # Distinct (file, function) pairs touched by at least one hunk.
    functions = set()
    # Hunks whose context did not yield a function name -- count one per hunk.
    orphan_hunk_count = 0
    lines_added = 0
    lines_deleted = 0
    hunks = 0

    current_file = None
    current_is_code = False
    for line in patch_text.splitlines():
        m = DIFF_FILE_RE.match(line)
        if m:
            current_file = m.group(2)
            files.add(current_file)
            current_is_code = current_file.endswith(CODE_EXT)
            if current_is_code:
                code_files.add(current_file)
            continue
        m = HUNK_RE.match(line)
        if m:
            hunks += 1
            ctx = (m.group(1) or '').strip()
            func = extract_func_from_hunk_context(ctx)
            if current_file and func:
                functions.add((current_file, func))
            elif current_file:
                # No enclosing function found -> count this hunk as one
                # modification unit (still a "site of modification").
                orphan_hunk_count += 1
            continue
        if line.startswith('+') and not line.startswith('+++'):
            lines_added += 1
        elif line.startswith('-') and not line.startswith('---'):
            lines_deleted += 1

    return {
        'files_modified': len(files),
        'code_files_modified': len(code_files),
        'functions_modified': len(functions),
        'orphan_hunks': orphan_hunk_count,
        'lines_modified': lines_added + lines_deleted,
        'lines_added': lines_added,
        'lines_deleted': lines_deleted,
        'hunks': hunks,
    }


def compute_summary(rows, keys):
    """rows: list of dicts. keys: metric names. Returns {key: {avg,median,max,min}}."""
    out = {}
    for k in keys:
        arr = np.array([r[k] for r in rows], dtype=float)
        out[k] = {
            'n': int(len(arr)),
            'avg': float(np.mean(arr)),
            'median': float(np.median(arr)),
            'max': float(np.max(arr)),
            'min': float(np.min(arr)),
        }
    return out


def write_rows_csv(rows, path):
    if not rows:
        return
    keys = ['instance_id', 'files_modified', 'code_files_modified',
            'functions_modified', 'orphan_hunks', 'lines_modified',
            'lines_added', 'lines_deleted', 'hunks']
    with open(path, 'w', newline='') as fp:
        w = csv.DictWriter(fp, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, '') for k in keys})


def plot_survival(rows, title, path, cutoff=1000):
    """Survival (CCDF) of lines_modified, x-axis truncated at cutoff."""
    lines = np.array([r['lines_modified'] for r in rows], dtype=int)
    lines = lines[lines > 0]
    if lines.size == 0:
        return
    sorted_lines = np.sort(lines)
    n = len(sorted_lines)
    ccdf = 1 - np.arange(n) / n
    fig, ax = plt.subplots(figsize=(5, 4))
    ax.plot(sorted_lines, ccdf, color='#4C72B0')
    ax.set_xscale('linear')
    ax.set_xlim(1, cutoff)
    ax.set_ylim(0, 1)
    ax.set_xlabel('Lines modified per fix patch')
    ax.set_ylabel('P(X >= x)')
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(path, dpi=150)
    plt.close()


def process(dataset_dir, name):
    bugs = []
    for f in sorted(glob.glob(os.path.join(dataset_dir, '*.json'))):
        bugs.extend(json.load(open(f)))
    rows = []
    for b in bugs:
        stats = analyze_patch(b.get('fix_patch', ''))
        stats['instance_id'] = b.get('instance_id', '')
        rows.append(stats)
    return rows


def main():
    print('Processing GCC ...')
    gcc_rows = process(GCC_DIR, 'gcc')
    print(f'  GCC bugs: {len(gcc_rows)}')
    print('Processing LLVM ...')
    llvm_rows = process(LLVM_DIR, 'llvm')
    print(f'  LLVM bugs: {len(llvm_rows)}')

    write_rows_csv(gcc_rows, os.path.join(OUT, 'fix_patch_stats_gcc.csv'))
    write_rows_csv(llvm_rows, os.path.join(OUT, 'fix_patch_stats_llvm.csv'))

    metrics = ['files_modified', 'functions_modified', 'lines_modified',
               'lines_added', 'lines_deleted', 'hunks']
    summary = {
        'gcc': compute_summary(gcc_rows, metrics),
        'llvm': compute_summary(llvm_rows, metrics),
    }
    # Percentage of fixes touching at most 100 lines.
    for name, rows in (('gcc', gcc_rows), ('llvm', llvm_rows)):
        lines = np.array([r['lines_modified'] for r in rows], dtype=int)
        under100 = float(np.mean(lines < 100) * 100)
        summary[name]['pct_lines_under_100'] = round(under100, 2)

    with open(os.path.join(OUT, 'fix_patch_summary.json'), 'w') as fp:
        json.dump(summary, fp, indent=2)

    plot_survival(gcc_rows, 'GCC fix patch size (CCDF, Dataset-Patch)',
                  os.path.join(OUT, 'fix_patch_lines_survival_gcc.png'))
    plot_survival(llvm_rows, 'LLVM fix patch size (CCDF, Dataset-Patch)',
                  os.path.join(OUT, 'fix_patch_lines_survival_llvm.png'))

    def report(name, metric):
        s = summary[name][metric]
        return (f'{name:5s} {metric:20s} '
                f'avg={s["avg"]:.2f}  median={s["median"]:.1f}  '
                f'max={s["max"]:.0f}  min={s["min"]:.0f}  n={s["n"]}')

    print()
    for name in ('gcc', 'llvm'):
        for m in metrics:
            print(' ', report(name, m))
        print(f'  {name:5s} pct_lines_under_100: {summary[name]["pct_lines_under_100"]}%')
        print()


if __name__ == '__main__':
    main()
