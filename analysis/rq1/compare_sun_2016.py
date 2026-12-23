#!/usr/bin/env python3
"""Compare Dataset-Full lifecycle statistics with Sun et al. 2016.

The embedded baseline constants cover T2–T4 for GCC and LLVM and T1–T2 for
GCC regressions. Per-stage T2–T3 and T3–T4 values are marked not reported for
the baseline study. CSV and LaTeX tables are written to ``results/rq1``.
"""

import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(SCRIPT_DIR)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)
from common.paths import result_dir  # noqa: E402

OUT_DIR = str(result_dir('rq1'))
SUMMARY_FILE = os.path.join(OUT_DIR, 'lifecycle_summary_full.json')
CSV_OUT = os.path.join(OUT_DIR, 'sun_comparison.csv')
TEX_OUT = os.path.join(OUT_DIR, 'sun_comparison.tex')


# Sun et al. 2016 numbers, hand-transcribed from the PDF.
# T2_T4 units: days.  T1_T2 units: days.
SUN = {
    'gcc': {
        'scope_years': '1999--2015',
        'total_fixed_bugs': None,     # Not explicitly given in the T2--T4 table
        'T2_T4': {
            'mean':   200.0,
            'median':  28.0,
            'sd':     448.0,
            'min':      1.0,
            'max':   5686.0,
        },
        # Figure 6(b) — regressions only, so N is different (1,248 regression bugs).
        'T1_T2_regressions': {
            'mean':   163.0,
            'median':  20.0,
            'sd':     335.0,
            'min':      1.0,
            'max':   3492.0,
            'n':     1248,
        },
        'T2_T3': None,   # Not reported
        'T3_T4': None,   # Not reported
    },
    'llvm': {
        'scope_years': '2003--2015',
        'total_fixed_bugs': None,
        'T2_T4': {
            'mean':   111.0,
            'median':   7.0,
            'sd':     268.0,
            'min':      1.0,
            'max':   2967.0,
        },
        'T1_T2_regressions': None,     # Sun did not analyze LLVM regressions
        'T2_T3': None,
        'T3_T4': None,
    },
}


def pct_delta(new, old):
    if old is None or old == 0 or new is None:
        return None
    return round(100.0 * (new - old) / old, 1)


def abs_delta(new, old):
    if new is None or old is None:
        return None
    return round(new - old, 2)


def main():
    if not os.path.exists(SUMMARY_FILE):
        raise SystemExit(f'Missing {SUMMARY_FILE}. Run compute_lifecycle_full.py first.')

    with open(SUMMARY_FILE) as f:
        summary = json.load(f)

    # Table 4 uses a common valid T3 subset for both stages.
    from rq1.study_tables import main as study_tables
    study_tables()
    write_comparison(summary)


def write_comparison(summary):
    import csv
    with open(os.path.join(OUT_DIR, 'table4.csv'), newline='') as f:
        valid = {(r['compiler'].lower(), r['interval']): float(r['days'])
                 for r in csv.DictReader(f)
                 if r['group'] == 'T3-valid' and r['stat'] == 'median'}
    rows = []
    for compiler in ('gcc', 'llvm'):
        s_us = summary.get(compiler, {})
        s_sun = SUN[compiler]
        phases = s_us.get('phases', {})

        # T2--T4 comparison
        us_t2t4 = phases.get('T2_T4', {})
        sun_t2t4 = s_sun['T2_T4']
        rows.append({
            'compiler': compiler.upper(),
            'metric': 'T2--T4 mean (days)',
            'sun': sun_t2t4['mean'],
            'ours': us_t2t4.get('mean'),
            'abs_delta': abs_delta(us_t2t4.get('mean'), sun_t2t4['mean']),
            'pct_delta': pct_delta(us_t2t4.get('mean'), sun_t2t4['mean']),
        })
        rows.append({
            'compiler': compiler.upper(),
            'metric': 'T2--T4 median (days)',
            'sun': sun_t2t4['median'],
            'ours': us_t2t4.get('median'),
            'abs_delta': abs_delta(us_t2t4.get('median'), sun_t2t4['median']),
            'pct_delta': pct_delta(us_t2t4.get('median'), sun_t2t4['median']),
        })
        rows.append({
            'compiler': compiler.upper(),
            'metric': 'T2--T4 max (days)',
            'sun': sun_t2t4['max'],
            'ours': us_t2t4.get('max'),
            'abs_delta': abs_delta(us_t2t4.get('max'), sun_t2t4['max']),
            'pct_delta': pct_delta(us_t2t4.get('max'), sun_t2t4['max']),
        })

        # T2--T3 and T3--T4: our contribution, Sun did not report
        for phase_key, phase_label in (('T2_T3', 'T2--T3 median (days)'),
                                        ('T3_T4', 'T3--T4 median (days)')):
            us_phase = valid[compiler, phase_key]
            rows.append({
                'compiler': compiler.upper(),
                'metric': phase_label.replace('(days)', '(days, T3-valid bugs)'),
                'sun': 'N/R',   # Not reported
                'ours': us_phase,
                'abs_delta': 'N/A',
                'pct_delta': 'N/A',
            })

        # T1--T2 with the available historical baseline
        if s_sun['T1_T2_regressions']:
            sun_t1t2 = s_sun['T1_T2_regressions']
            us_t1t2 = phases.get('T1_T2', {})
            rows.append({
                'compiler': compiler.upper(),
                'metric': 'T1--T2 mean (days, GCC regressions)',
                'sun': sun_t1t2['mean'],
                'ours': us_t1t2.get('mean'),
                'abs_delta': abs_delta(us_t1t2.get('mean'), sun_t1t2['mean']),
                'pct_delta': pct_delta(us_t1t2.get('mean'), sun_t1t2['mean']),
            })
            rows.append({
                'compiler': compiler.upper(),
                'metric': 'T1--T2 median (days, GCC regressions)',
                'sun': sun_t1t2['median'],
                'ours': us_t1t2.get('median'),
                'abs_delta': abs_delta(us_t1t2.get('median'), sun_t1t2['median']),
                'pct_delta': pct_delta(us_t1t2.get('median'), sun_t1t2['median']),
            })

        if not s_sun['T1_T2_regressions']:
            for statistic in ('mean', 'median'):
                rows.append({'compiler': compiler.upper(),
                             'metric': f'T1--T2 {statistic} (days, T1-valid bugs)',
                             'sun': 'N/R', 'ours': phases.get('T1_T2', {}).get(statistic),
                             'abs_delta': 'N/A', 'pct_delta': 'N/A'})

    # Write CSV
    with open(CSV_OUT, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)
    print(f'CSV saved: {CSV_OUT}')

    # Write the LaTeX summary table.
    with open(TEX_OUT, 'w') as f:
        f.write('% Sun et al. 2016 vs. this study (Dataset-Full)\n')
        f.write('% Generated by compare_sun_2016.py.\n')
        f.write('% Sun scope: GCC 1999-2015, LLVM 2003-2015. Ours: 2016-2025.\n')
        f.write('% Sun did not report T2--T3 / T3--T4 decomposition (marked N/R).\n')
        f.write('\\begin{table}[t]\n')
        f.write('\\centering\n')
        f.write('\\caption{Lifecycle comparison with Sun et al.~\\cite{gcc-llvm-issta16}. '
                "Numbers are in days on the ``fixed bugs'' subset of each dataset. "
                'Sun did not decompose T2--T4 at the first detected acceleration in '
                'comment activity. Those cells are marked N/R (not reported).}\n')
        f.write('\\label{tab:sun-comparison}\n')
        f.write('\\begin{tabular}{llrrrr}\n')
        f.write('\\toprule\n')
        f.write('Compiler & Metric & Sun 2016 & Ours & $\\Delta$ (days) & $\\Delta$ (\\%) \\\\\n')
        f.write('\\midrule\n')
        for r in rows:
            def fmt(v):
                if v is None:
                    return '--'
                if isinstance(v, (int, float)):
                    return f'{v:.2f}' if isinstance(v, float) else f'{v}'
                return str(v)
            f.write(f"{r['compiler']} & {r['metric']} & {fmt(r['sun'])} & "
                    f"{fmt(r['ours'])} & {fmt(r['abs_delta'])} & "
                    f"{fmt(r['pct_delta'])} \\\\\n")
        f.write('\\bottomrule\n')
        f.write('\\end{tabular}\n')
        f.write('\\end{table}\n')
    print(f'LaTeX saved: {TEX_OUT}')

    # Print summary
    print('\n=== Sun 2016 vs. Ours (Dataset-Full) ===')
    for r in rows:
        print(f"  [{r['compiler']}] {r['metric']:45s} "
              f"Sun={r['sun']!s:>8s}  Ours={r['ours']!s:>8s}  "
              f"Δ={r['abs_delta']!s:>8s}  Δ%={r['pct_delta']!s:>6s}")


if __name__ == '__main__':
    main()
