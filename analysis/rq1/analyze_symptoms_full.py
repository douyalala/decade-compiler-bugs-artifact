"""Compute GCC and LLVM symptom distributions over Dataset-Full.

Bugs are assigned to Crash, Correctness, Miscompilation, Diagnostic,
Misoptimization, or Uncategorized using tracker metadata and the shared title
fallback. CSV distributions, donut charts, and a JSON summary are written to
``results/rq1``.
"""

import csv
import glob
import json
import os
import sys
from collections import Counter

# Make the shared modules importable regardless of CWD.
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(SCRIPT_DIR)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from common.loaders import load_instances  # noqa: E402
from common.component_keyword_analysis import (  # noqa: E402
    classify_instances_by_keywords,
    classify_llvm_instances_by_labels,
)
from common.visualization import plot_keyword_classification_donut  # noqa: E402
from common.paths import DATA_ROOT, result_dir  # noqa: E402

DATASET_ROOT = str(DATA_ROOT)
OUTPUT_DIR = str(result_dir('rq1'))
os.makedirs(OUTPUT_DIR, exist_ok=True)

REAL_CATEGORIES = ['Crash', 'Correctness', 'Miscompilation',
                   'Diagnostic', 'Misoptimization']


def _load_dataset(subdir: str):
    pattern = os.path.join(DATASET_ROOT, subdir, '*.json')
    shards = sorted(glob.glob(pattern))
    if not shards:
        raise FileNotFoundError(
            f'No JSON files under {os.path.join(DATASET_ROOT, subdir)}'
        )
    instances = []
    for shard in shards:
        instances.extend(load_instances(shard))
    return instances


def _summarise(classification, total_n):
    """Convert `classify_*` result into a two-view summary:

    - Overall view (denominator = total_n): every category + Uncategorized
      shown with count and percentage.
    - Classified-only view (denominator = classified_n): only the five real
      symptom categories, percentages sum to 100.
    """
    counts = Counter({cat: classification[cat]['count'] for cat in REAL_CATEGORIES})
    uncategorized = classification['Uncategorized']['count']
    classified_n = sum(counts.values())

    overall = []
    for cat in REAL_CATEGORIES:
        cnt = counts[cat]
        pct = (100.0 * cnt / total_n) if total_n else 0.0
        overall.append({'category': cat, 'count': cnt, 'pct_over_total': pct})
    overall.append({'category': 'Uncategorized',
                    'count': uncategorized,
                    'pct_over_total': (100.0 * uncategorized / total_n) if total_n else 0.0})

    classified_only = []
    for cat in REAL_CATEGORIES:
        cnt = counts[cat]
        pct = (100.0 * cnt / classified_n) if classified_n else 0.0
        classified_only.append({'category': cat, 'count': cnt,
                                'pct_over_classified': pct})

    return {
        'total_n': total_n,
        'classified_n': classified_n,
        'uncategorized_n': uncategorized,
        'coverage_pct': (100.0 * classified_n / total_n) if total_n else 0.0,
        'overall_rows': overall,
        'classified_rows': classified_only,
    }


def _write_csv(csv_path, summary):
    with open(csv_path, 'w', encoding='utf-8', newline='') as fp:
        writer = csv.writer(fp)
        writer.writerow(['category', 'count', 'pct_over_total',
                         'pct_over_classified'])
        classified_by_cat = {r['category']: r['pct_over_classified']
                             for r in summary['classified_rows']}
        for row in summary['overall_rows']:
            cat = row['category']
            writer.writerow([
                cat,
                row['count'],
                f"{row['pct_over_total']:.2f}",
                f"{classified_by_cat.get(cat, 0.0):.2f}" if cat in classified_by_cat else '',
            ])


def _print_summary(name, summary):
    print(f"\n=== {name} ===")
    print(f"  total       : {summary['total_n']}")
    print(f"  classified  : {summary['classified_n']} "
          f"({summary['coverage_pct']:.2f}% of total)")
    print(f"  uncategorized: {summary['uncategorized_n']} "
          f"({100.0 - summary['coverage_pct']:.2f}% of total)")
    print()
    print("  Overall view (denominator = total_n):")
    for row in summary['overall_rows']:
        print(f"    {row['category']:>15s}  "
              f"{row['count']:>6d}  {row['pct_over_total']:>6.2f}%")
    print()
    print("  Classified-only view (denominator = classified_n):")
    for row in summary['classified_rows']:
        print(f"    {row['category']:>15s}  "
              f"{row['count']:>6d}  {row['pct_over_classified']:>6.2f}%")


def _classification_for_donut(classification):
    """Return a dict shape accepted by plot_keyword_classification_donut,
    where percentages are calculated over the classified subset only (so the
    donut sums to 100%)."""
    donut = {}
    classified_n = sum(classification[c]['count'] for c in REAL_CATEGORIES)
    for cat in REAL_CATEGORIES:
        cnt = classification[cat]['count']
        pct = (100.0 * cnt / classified_n) if classified_n else 0.0
        donut[cat] = {'count': cnt, 'percentage': pct}
    return donut


def _run(compiler_name, subdir, classify_fn, out_prefix):
    print(f'\n>>> Loading {compiler_name} Dataset-Full ({subdir})')
    instances = _load_dataset(subdir)
    total_n = len(instances)

    classification = classify_fn(instances)
    summary = _summarise(classification, total_n)
    _print_summary(compiler_name, summary)

    csv_path = os.path.join(OUTPUT_DIR, f'{out_prefix}_symptom_distribution_full.csv')
    _write_csv(csv_path, summary)
    print(f"  wrote {csv_path}")

    donut_data = _classification_for_donut(classification)
    donut_path = os.path.join(OUTPUT_DIR, f'{out_prefix}_symptom_donut_full.png')
    plot_keyword_classification_donut(donut_data, donut_path)

    return summary


def main():
    gcc_summary = _run('GCC', 'dataset_full/gcc',
                       classify_instances_by_keywords, 'gcc')
    llvm_summary = _run('LLVM', 'dataset_full/llvm',
                        classify_llvm_instances_by_labels, 'llvm')

    json_path = os.path.join(OUTPUT_DIR, 'symptom_distribution_full_summary.json')
    with open(json_path, 'w', encoding='utf-8') as fp:
        json.dump(
            {
                'GCC': gcc_summary,
                'LLVM': llvm_summary,
            },
            fp,
            indent=2,
        )
    print(f"\nwrote {json_path}")


if __name__ == '__main__':
    main()
