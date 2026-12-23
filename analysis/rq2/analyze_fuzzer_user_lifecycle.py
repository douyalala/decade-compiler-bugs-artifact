#!/usr/bin/env python3
"""Compare lifecycle phases by fuzzing-marker classification.

For each compiler and lifecycle phase, the script computes descriptive
statistics and a two-sided Mann–Whitney U test with rank-biserial effect size.
Outputs are written to ``results/rq2``.
"""

import json
import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import mannwhitneyu

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(SCRIPT_DIR)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)
from common.paths import RESULTS_ROOT, result_dir  # noqa: E402

OUTPUT_DIR = str(result_dir(os.environ.get('DECADE_BUGS_RESULT_SUBDIR', 'rq2')))
GCC_CSV = str(RESULTS_ROOT / 'rq1' / 'time_intervals_full_gcc.csv')
LLVM_CSV = str(RESULTS_ROOT / 'rq1' / 'time_intervals_full_llvm.csv')
CSV_OUT = os.path.join(OUTPUT_DIR, 'fuzzer_user_lifecycle_summary.csv')
JSON_OUT = os.path.join(OUTPUT_DIR, 'fuzzer_user_lifecycle_stats.json')

PHASES = ['T2_T4_days', 'T2_T3_days', 'T3_T4_days']


def group_stats(series):
    s = series.dropna()
    s = s[s >= 0]
    if s.empty:
        return {'n': 0, 'mean': None, 'median': None, 'p25': None, 'p75': None}
    return {
        'n': int(s.size),
        'mean': round(float(s.mean()), 2),
        'median': round(float(s.median()), 2),
        'p25': round(float(np.percentile(s, 25)), 2),
        'p75': round(float(np.percentile(s, 75)), 2),
    }


def compare(df, phase):
    fz = df[df['is_fuzzer'] == True][phase].dropna().values
    fz = fz[fz >= 0]
    us = df[df['is_fuzzer'] == False][phase].dropna().values
    us = us[us >= 0]
    if len(fz) < 5 or len(us) < 5:
        return None
    U, p = mannwhitneyu(fz, us, alternative='two-sided')
    n1, n2 = len(fz), len(us)
    # rank-biserial: positive means shorter times in the fuzzer-marked group
    rb = 1.0 - 2.0 * U / (n1 * n2)
    return {
        'n_fuzzer': n1, 'n_user': n2,
        'median_fuzzer': round(float(np.median(fz)), 2),
        'median_user': round(float(np.median(us)), 2),
        'mean_fuzzer': round(float(np.mean(fz)), 2),
        'mean_user': round(float(np.mean(us)), 2),
        'U': float(U), 'p': float(p),
        'rank_biserial': round(float(rb), 3),
    }


def main():
    gcc = pd.read_csv(GCC_CSV)
    llvm = pd.read_csv(LLVM_CSV)

    with open(os.path.join(OUTPUT_DIR, "fuzzer_user_classification_full.json")) as source:
        classifications = json.load(source)
    rows = []
    stats = {}
    for compiler, df in (('gcc', gcc), ('llvm', llvm)):
        labels = {row['instance_id']: row['is_fuzzer'] for row in classifications[compiler.upper()]}
        df['is_fuzzer'] = df['instance_id'].astype(str).map(labels)
        if df['is_fuzzer'].isna().any():
            raise ValueError(f'{compiler}: lifecycle row without a Dataset-Full issue')
        n_fz = int((df['is_fuzzer'] == True).sum())
        n_us = int((df['is_fuzzer'] == False).sum())
        print(f'[{compiler.upper()}] fuzzer-found: {n_fz}, non-fuzzer-marked: {n_us}')

        for phase in PHASES:
            for group_name, mask in (('fuzzer', df['is_fuzzer'] == True),
                                     ('user',   df['is_fuzzer'] == False)):
                sub = df[mask]
                st = group_stats(sub[phase])
                rows.append({'compiler': compiler, 'phase': phase,
                             'group': group_name, **st})

        stats[compiler] = {
            'n_fuzzer': n_fz, 'n_user': n_us,
            'mwu': {phase: compare(df, phase) for phase in PHASES},
        }

    pd.DataFrame(rows).to_csv(CSV_OUT, index=False)
    print(f'CSV saved: {CSV_OUT}')

    with open(JSON_OUT, 'w') as f:
        json.dump(stats, f, indent=2)
    print(f'Stats saved: {JSON_OUT}')

    # Print highlights
    print('\n=== Fuzzer vs. User medians (days) ===')
    print(pd.DataFrame(rows).pivot_table(
        index=['compiler','phase'], columns='group', values='median').round(2).to_string())
    print('\n=== Mann-Whitney U (fuzzer vs user) ===')
    for c in ('gcc', 'llvm'):
        for phase in PHASES:
            r = stats[c]['mwu'][phase]
            if r is None: continue
            print(f'  [{c}] {phase}: '
                  f'med {r["median_fuzzer"]:6.2f}(fz) vs {r["median_user"]:6.2f}(us)  '
                  f'p={r["p"]:.2e}  rb={r["rank_biserial"]:+.3f}')


if __name__ == '__main__':
    main()
