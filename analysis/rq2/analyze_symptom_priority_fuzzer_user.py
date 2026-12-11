"""Compare symptoms and priority by fuzzing-marker classification.

The analysis uses Dataset-Full. Symptom distributions are compared for GCC
and LLVM with chi-square tests and Cramer's V. GCC priorities are compared
with a Mann–Whitney U test. Tables, figures, and statistical summaries are
written to ``results/rq2``.
"""

import csv
import glob
import json
import os
import sys
from collections import Counter

import numpy as np
try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
except ImportError:  # figures are optional; the statistics below are not
    plt = None
from scipy.stats import chi2_contingency, mannwhitneyu

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(SCRIPT_DIR)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from common.loaders import load_instances  # noqa: E402
from common.component_keyword_analysis import (  # noqa: E402
    classify_instances_by_keywords,
    classify_llvm_instances_by_labels,
)

from common.paths import DATA_ROOT, result_dir  # noqa: E402

DATASET_ROOT = str(DATA_ROOT)
OUTPUT_DIR = str(result_dir(os.environ.get('DECADE_BUGS_RESULT_SUBDIR', 'rq2')))
os.makedirs(OUTPUT_DIR, exist_ok=True)

CATEGORIES = ['Crash', 'Correctness', 'Miscompilation',
              'Diagnostic', 'Misoptimization', 'Uncategorized']
PRIORITIES = ['P1', 'P2', 'P3', 'P4', 'P5']

# Use the same group colors across generated charts.
GROUP_COLORS = {'fuzzer-found': '#D55E00', 'non-fuzzer-marked': '#0072B2'}


def _load_dataset(subdir):
    pattern = os.path.join(DATASET_ROOT, subdir, '*.json')
    shards = sorted(glob.glob(pattern))
    if not shards:
        raise FileNotFoundError(f'No JSON files under {pattern}')
    instances = []
    for shard in shards:
        instances.extend(load_instances(shard))
    return instances


def _cramers_v(chi2, n, r, c):
    denom = min(r - 1, c - 1)
    if denom == 0 or n == 0:
        return float('nan')
    return float(np.sqrt(chi2 / (n * denom)))


def _load_fuzzer_labels():
    path = os.path.join(OUTPUT_DIR, 'fuzzer_user_classification_full.json')
    with open(path, 'r', encoding='utf-8') as fp:
        data = json.load(fp)
    out = {}
    for compiler, records in data.items():
        out[compiler] = {r['instance_id']: r['is_fuzzer'] for r in records}
    return out


def _build_symptom_id_map(classification):
    """Reverse the classify_* result: instance_id -> category."""
    out = {}
    for cat in CATEGORIES:
        for iid in classification[cat]['instances']:
            out[iid] = cat
    return out


def _symptom_contingency(instances, fuzzer_map, symptom_map):
    """Return (fuzzer_counter, user_counter) each Counter over CATEGORIES."""
    fuzzer_ct = Counter()
    user_ct = Counter()
    for inst in instances:
        iid = inst.get('instance_id')
        cat = symptom_map.get(iid, 'Uncategorized')
        if fuzzer_map.get(iid, False):
            fuzzer_ct[cat] += 1
        else:
            user_ct[cat] += 1
    return fuzzer_ct, user_ct


def _write_symptom_csv(csv_path, fuzzer_ct, user_ct):
    fuzzer_n = sum(fuzzer_ct.values())
    user_n = sum(user_ct.values())
    with open(csv_path, 'w', encoding='utf-8', newline='') as fp:
        w = csv.writer(fp)
        w.writerow(['group', 'total'] + [f'{c}_count' for c in CATEGORIES]
                                     + [f'{c}_pct' for c in CATEGORIES])
        for label, ct, n in [('fuzzer-found', fuzzer_ct, fuzzer_n),
                              ('non-fuzzer-marked', user_ct, user_n)]:
            counts = [ct[c] for c in CATEGORIES]
            pcts = [(100.0 * v / n) if n else 0.0 for v in counts]
            w.writerow([label, n] + counts + [f'{p:.2f}' for p in pcts])


def _bar_chart(fuzzer_ct, user_ct, out_path, title=None):
    if plt is None:
        return
    fuzzer_n = max(sum(fuzzer_ct.values()), 1)
    user_n = max(sum(user_ct.values()), 1)
    fuzzer_pct = [100.0 * fuzzer_ct[c] / fuzzer_n for c in CATEGORIES]
    user_pct = [100.0 * user_ct[c] / user_n for c in CATEGORIES]
    x = np.arange(len(CATEGORIES))
    width = 0.38

    fig, ax = plt.subplots(figsize=(10, 5.5))
    b1 = ax.bar(x - width / 2, fuzzer_pct, width, label='fuzzer-found',
                color=GROUP_COLORS['fuzzer-found'])
    b2 = ax.bar(x + width / 2, user_pct, width, label='non-fuzzer-marked',
                color=GROUP_COLORS['non-fuzzer-marked'])
    ax.set_xticks(x)
    ax.set_xticklabels(CATEGORIES, rotation=20, ha='right', fontsize=15)
    ax.set_ylabel('Share within group (%)', fontsize=18)
    ax.tick_params(axis='y', labelsize=14)
    ax.grid(axis='y', linestyle=':', alpha=0.5)
    ax.legend(fontsize=15, frameon=False, loc='upper center')
    for bars, pcts in [(b1, fuzzer_pct), (b2, user_pct)]:
        for bar, pct in zip(bars, pcts):
            if pct >= 3.0:
                ax.text(bar.get_x() + bar.get_width() / 2,
                        bar.get_height() + 0.5,
                        f'{pct:.1f}%', ha='center', va='bottom', fontsize=10)
    fig.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches='tight')
    plt.close(fig)
    print(f'  Saved to: {out_path}')


def _run_symptom(compiler, subdir, classify_fn, fuzzer_map, out_prefix):
    instances = _load_dataset(subdir)
    classification = classify_fn(instances)
    symptom_map = _build_symptom_id_map(classification)
    fuzzer_ct, user_ct = _symptom_contingency(instances, fuzzer_map, symptom_map)

    table = np.array([[fuzzer_ct[c] for c in CATEGORIES],
                      [user_ct[c] for c in CATEGORIES]])
    chi2, p, dof, _ = chi2_contingency(table)
    v = _cramers_v(chi2, table.sum(), table.shape[0], table.shape[1])

    csv_path = os.path.join(OUTPUT_DIR, f'fuzzer_user_symptom_{out_prefix}.csv')
    _write_symptom_csv(csv_path, fuzzer_ct, user_ct)
    png_path = os.path.join(OUTPUT_DIR, f'fuzzer_user_bars_{out_prefix}.png')
    _bar_chart(fuzzer_ct, user_ct, png_path)

    print(f'\n=== {compiler} symptom contingency ===')
    print(f'  fuzzer_n = {sum(fuzzer_ct.values())}, user_n = {sum(user_ct.values())}')
    print(f'  chi2 = {chi2:.2f}, dof = {dof}, p = {p:.4e}, Cramer V = {v:.3f}')
    for c in CATEGORIES:
        fn = sum(fuzzer_ct.values()) or 1
        un = sum(user_ct.values()) or 1
        print(f'    {c:>15s}: fuzzer {fuzzer_ct[c]:>5d} ({100.0*fuzzer_ct[c]/fn:5.2f}%)   '
              f'user {user_ct[c]:>6d} ({100.0*user_ct[c]/un:5.2f}%)')

    return {
        'compiler': compiler,
        'fuzzer_n': int(sum(fuzzer_ct.values())),
        'user_n': int(sum(user_ct.values())),
        'chi2': float(chi2),
        'p_value': float(p),
        'dof': int(dof),
        'cramers_v': float(v),
        'fuzzer_counts': {c: int(fuzzer_ct[c]) for c in CATEGORIES},
        'user_counts': {c: int(user_ct[c]) for c in CATEGORIES},
    }


def _run_priority_gcc(instances, fuzzer_map):
    """GCC only: compare fuzzer vs user across P1..P5."""
    fuzzer_ct = Counter()
    user_ct = Counter()
    fuzzer_scores = []
    user_scores = []
    for inst in instances:
        iid = inst.get('instance_id')
        pri = inst.get('priority')
        if pri not in PRIORITIES:
            continue
        score = int(pri[1])
        if fuzzer_map.get(iid, False):
            fuzzer_ct[pri] += 1
            fuzzer_scores.append(score)
        else:
            user_ct[pri] += 1
            user_scores.append(score)

    # Mann-Whitney U (two-sided).  We rank scores 1..5; lower means higher priority.
    u_stat, u_p = mannwhitneyu(fuzzer_scores, user_scores, alternative='two-sided')
    # Also chi-square for completeness on the 2x5 table.
    table = np.array([[fuzzer_ct[p] for p in PRIORITIES],
                      [user_ct[p] for p in PRIORITIES]])
    chi2, chi_p, dof, _ = chi2_contingency(table)
    v = _cramers_v(chi2, table.sum(), table.shape[0], table.shape[1])

    csv_path = os.path.join(OUTPUT_DIR, 'fuzzer_user_priority_gcc.csv')
    with open(csv_path, 'w', encoding='utf-8', newline='') as fp:
        w = csv.writer(fp)
        w.writerow(['group', 'total'] + [f'{p}_count' for p in PRIORITIES]
                                     + [f'{p}_pct' for p in PRIORITIES])
        for label, ct in [('fuzzer-found', fuzzer_ct),
                           ('non-fuzzer-marked', user_ct)]:
            n = sum(ct.values())
            counts = [ct[p] for p in PRIORITIES]
            pcts = [(100.0 * v / n) if n else 0.0 for v in counts]
            w.writerow([label, n] + counts + [f'{q:.2f}' for q in pcts])

    # Priority chart
    if plt is None:
        print('  matplotlib unavailable; skipping figure')
    else:
        x = np.arange(len(PRIORITIES))
        width = 0.38
        fuzzer_n = max(sum(fuzzer_ct.values()), 1)
        user_n = max(sum(user_ct.values()), 1)
        fuzzer_pct = [100.0 * fuzzer_ct[p] / fuzzer_n for p in PRIORITIES]
        user_pct = [100.0 * user_ct[p] / user_n for p in PRIORITIES]

        fig, ax = plt.subplots(figsize=(9, 5))
        b1 = ax.bar(x - width / 2, fuzzer_pct, width, label='fuzzer-found',
                    color=GROUP_COLORS['fuzzer-found'])
        b2 = ax.bar(x + width / 2, user_pct, width, label='non-fuzzer-marked',
                    color=GROUP_COLORS['non-fuzzer-marked'])
        ax.set_xticks(x)
        ax.set_xticklabels(PRIORITIES, fontsize=16)
        ax.set_ylabel('Share within group (%)', fontsize=18)
        ax.tick_params(axis='y', labelsize=14)
        ax.grid(axis='y', linestyle=':', alpha=0.5)
        ax.legend(fontsize=15, frameon=False, loc='upper right')
        for bars, pcts in [(b1, fuzzer_pct), (b2, user_pct)]:
            for bar, pct in zip(bars, pcts):
                if pct >= 1.5:
                    ax.text(bar.get_x() + bar.get_width() / 2,
                            bar.get_height() + 0.5,
                            f'{pct:.1f}%', ha='center', va='bottom', fontsize=11)
        png_path = os.path.join(OUTPUT_DIR, 'fuzzer_user_priority_gcc.png')
        fig.tight_layout()
        fig.savefig(png_path, dpi=300, bbox_inches='tight')
        plt.close(fig)
        print(f'  Saved to: {png_path}')

    print('\n=== GCC priority contingency ===')
    print(f'  fuzzer_n = {sum(fuzzer_ct.values())}, user_n = {sum(user_ct.values())}')
    print(f'  chi2 = {chi2:.2f}, dof = {dof}, p = {chi_p:.4e}, Cramer V = {v:.3f}')
    print(f'  Mann-Whitney U = {u_stat:.1f}, p = {u_p:.4e}  (lower P = higher priority)')
    print(f'  fuzzer mean priority score = {np.mean(fuzzer_scores):.2f}')
    print(f'  user   mean priority score = {np.mean(user_scores):.2f}')

    return {
        'fuzzer_n': int(sum(fuzzer_ct.values())),
        'user_n': int(sum(user_ct.values())),
        'chi2': float(chi2),
        'chi_p_value': float(chi_p),
        'chi_dof': int(dof),
        'cramers_v': float(v),
        'mannwhitney_u': float(u_stat),
        'mannwhitney_p_value': float(u_p),
        'fuzzer_mean_score': float(np.mean(fuzzer_scores)),
        'user_mean_score': float(np.mean(user_scores)),
        'fuzzer_counts': {p: int(fuzzer_ct[p]) for p in PRIORITIES},
        'user_counts': {p: int(user_ct[p]) for p in PRIORITIES},
    }


def main():
    fuzzer_labels = _load_fuzzer_labels()

    gcc_full = _load_dataset('dataset_full/gcc')
    llvm_full = _load_dataset('dataset_full/llvm')

    gcc_result = _run_symptom(
        'GCC', 'dataset_full/gcc',
        classify_instances_by_keywords,
        fuzzer_labels['GCC'], 'gcc',
    )
    # Note: to avoid re-reading GCC shards, pass the loaded instances via a
    # closure.  We simply re-load; disk is fast enough for a 24-shard read.
    llvm_result = _run_symptom(
        'LLVM', 'dataset_full/llvm',
        classify_llvm_instances_by_labels,
        fuzzer_labels['LLVM'], 'llvm',
    )

    priority_result = _run_priority_gcc(gcc_full, fuzzer_labels['GCC'])

    txt_path = os.path.join(OUTPUT_DIR, 'fuzzer_user_statistics.txt')
    with open(txt_path, 'w', encoding='utf-8') as fp:
        fp.write('Fuzzing-marker statistical tests\n')
        fp.write('=' * 70 + '\n\n')
        for tag, r in [('GCC symptom (2x6)', gcc_result),
                        ('LLVM symptom (2x6)', llvm_result)]:
            fp.write(f'{tag}\n')
            fp.write(f'  fuzzer_n = {r["fuzzer_n"]}, user_n = {r["user_n"]}\n')
            fp.write(f'  chi2 = {r["chi2"]:.2f}, dof = {r["dof"]}, '
                     f'p = {r["p_value"]:.4e}, Cramer V = {r["cramers_v"]:.3f}\n\n')
        fp.write('GCC priority (P1..P5 as ordinal 1..5)\n')
        fp.write(f'  fuzzer_n = {priority_result["fuzzer_n"]}, '
                 f'user_n = {priority_result["user_n"]}\n')
        fp.write(f'  Mann-Whitney U = {priority_result["mannwhitney_u"]:.1f}, '
                 f'p = {priority_result["mannwhitney_p_value"]:.4e}\n')
        fp.write(f'  mean priority score: fuzzer = {priority_result["fuzzer_mean_score"]:.2f}, '
                 f'user = {priority_result["user_mean_score"]:.2f}\n')
        fp.write(f'  chi2 (2x5) = {priority_result["chi2"]:.2f}, '
                 f'dof = {priority_result["chi_dof"]}, '
                 f'p = {priority_result["chi_p_value"]:.4e}, '
                 f'Cramer V = {priority_result["cramers_v"]:.3f}\n')
    print(f'\nwrote {txt_path}')

    json_path = os.path.join(OUTPUT_DIR, 'fuzzer_user_statistics.json')
    with open(json_path, 'w', encoding='utf-8') as fp:
        json.dump({
            'GCC_symptom': gcc_result,
            'LLVM_symptom': llvm_result,
            'GCC_priority': priority_result,
        }, fp, indent=2)
    print(f'wrote {json_path}')


if __name__ == '__main__':
    main()
