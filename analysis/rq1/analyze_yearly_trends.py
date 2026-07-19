"""Compute annual GCC and LLVM symptom trends over Dataset-Full.

The CSV outputs retain total and classified counts by year. Stacked-area and
line charts use symptom shares within the classified subset and are written to
``results/rq1``.
"""

import argparse
import csv
import glob
import json
import os
import sys
from collections import defaultdict

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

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
OUTPUT_DIR = str(result_dir('rq1'))
os.makedirs(OUTPUT_DIR, exist_ok=True)

REAL_CATEGORIES = ['Crash', 'Correctness', 'Miscompilation',
                   'Diagnostic', 'Misoptimization']

# A colour-blind-friendly palette (Wong 2011).  Order matches REAL_CATEGORIES.
CATEGORY_COLORS = {
    'Crash':          '#D55E00',  # vermillion
    'Correctness':    '#0072B2',  # blue
    'Miscompilation': '#CC79A7',  # reddish purple
    'Diagnostic':     '#009E73',  # bluish green
    'Misoptimization':'#E69F00',  # orange
}


def _load_dataset(subdir):
    pattern = os.path.join(DATASET_ROOT, subdir, '*.json')
    shards = sorted(glob.glob(pattern))
    if not shards:
        raise FileNotFoundError(f'No JSON files under {pattern}')
    instances = []
    for shard in shards:
        instances.extend(load_instances(shard))
    return instances


def _parse_year(instance):
    """Return the four-digit year from ``created_at`` or None."""
    ts = instance.get('created_at')
    if not ts or not isinstance(ts, str) or len(ts) < 4:
        return None
    try:
        return int(ts[:4])
    except ValueError:
        return None


def _build_id_to_category(classification):
    id_to_cat = {}
    for cat in REAL_CATEGORIES + ['Uncategorized']:
        for inst_id in classification[cat]['instances']:
            id_to_cat[inst_id] = cat
    return id_to_cat


def _yearly_counts(instances, id_to_cat, start_year, end_year):
    """Return dict year -> dict cat -> count, plus totals per year.
    Years outside [start_year, end_year] are dropped."""
    counts = defaultdict(lambda: defaultdict(int))
    for inst in instances:
        year = _parse_year(inst)
        if year is None or year < start_year or year > end_year:
            continue
        inst_id = inst.get('instance_id')
        cat = id_to_cat.get(inst_id, 'Uncategorized')
        counts[year][cat] += 1
    return counts


def _to_csv(counts, csv_path, start_year, end_year):
    """CSV: one row per (year, category) with count and pct_over_classified,
    plus a totals row per year for auditing."""
    with open(csv_path, 'w', encoding='utf-8', newline='') as fp:
        writer = csv.writer(fp)
        writer.writerow(['year', 'category', 'count',
                         'total_year', 'classified_year',
                         'pct_over_classified'])
        for year in range(start_year, end_year + 1):
            year_counts = counts.get(year, {})
            total_year = sum(year_counts.values())
            classified_year = sum(year_counts.get(cat, 0) for cat in REAL_CATEGORIES)
            for cat in REAL_CATEGORIES:
                cnt = year_counts.get(cat, 0)
                pct = (100.0 * cnt / classified_year) if classified_year else 0.0
                writer.writerow([year, cat, cnt, total_year, classified_year,
                                 f'{pct:.2f}'])
            writer.writerow([year, 'Uncategorized',
                             year_counts.get('Uncategorized', 0),
                             total_year, classified_year, ''])


def _matrix(counts, start_year, end_year):
    """Return (years, mat) where mat[cat_idx, year_idx] = share (percentage
    over classified) in that year."""
    years = list(range(start_year, end_year + 1))
    mat = np.zeros((len(REAL_CATEGORIES), len(years)), dtype=float)
    for j, year in enumerate(years):
        year_counts = counts.get(year, {})
        classified_year = sum(year_counts.get(c, 0) for c in REAL_CATEGORIES)
        for i, cat in enumerate(REAL_CATEGORIES):
            cnt = year_counts.get(cat, 0)
            mat[i, j] = (100.0 * cnt / classified_year) if classified_year else 0.0
    return years, mat


def _plot_stackarea(years, mat, out_path, compiler_name):
    fig, ax = plt.subplots(figsize=(10, 5.5))
    colours = [CATEGORY_COLORS[c] for c in REAL_CATEGORIES]
    ax.stackplot(years, mat, labels=REAL_CATEGORIES, colors=colours, alpha=0.9)
    ax.set_xlim(years[0], years[-1])
    ax.set_ylim(0, 100)
    ax.set_xlabel('Year', fontsize=20)
    ax.set_ylabel('Share of classified bugs (%)', fontsize=20)
    ax.tick_params(axis='both', labelsize=16)
    ax.set_xticks(years)
    ax.grid(True, axis='y', linestyle=':', alpha=0.5)
    ax.legend(loc='center left', bbox_to_anchor=(1.01, 0.5), fontsize=16,
              frameon=False)
    fig.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches='tight')
    plt.close(fig)
    print(f'  Saved to: {out_path}')


def _plot_lineplot(years, mat, out_path, compiler_name):
    fig, ax = plt.subplots(figsize=(10, 5.5))
    for i, cat in enumerate(REAL_CATEGORIES):
        ax.plot(years, mat[i, :], marker='o', markersize=7, linewidth=2.2,
                color=CATEGORY_COLORS[cat], label=cat)
    ax.set_xlabel('Year', fontsize=20)
    ax.set_ylabel('Share of classified bugs (%)', fontsize=20)
    ax.tick_params(axis='both', labelsize=16)
    ax.set_xticks(years)
    ax.grid(True, linestyle=':', alpha=0.5)
    ax.legend(loc='center left', bbox_to_anchor=(1.01, 0.5), fontsize=16,
              frameon=False)
    fig.tight_layout()
    fig.savefig(out_path, dpi=300, bbox_inches='tight')
    plt.close(fig)
    print(f'  Saved to: {out_path}')


def _run(compiler_name, subdir, classify_fn, prefix, start_year, end_year):
    print(f'\n>>> Loading {compiler_name} Dataset-Full ({subdir})')
    instances = _load_dataset(subdir)
    classification = classify_fn(instances)
    id_to_cat = _build_id_to_category(classification)

    counts = _yearly_counts(instances, id_to_cat, start_year, end_year)
    csv_path = os.path.join(OUTPUT_DIR, f'yearly_trend_{prefix}.csv')
    _to_csv(counts, csv_path, start_year, end_year)
    print(f'  wrote {csv_path}')

    years, mat = _matrix(counts, start_year, end_year)

    stack_path = os.path.join(OUTPUT_DIR, f'yearly_trend_{prefix}.png')
    _plot_stackarea(years, mat, stack_path, compiler_name)

    line_path = os.path.join(OUTPUT_DIR, f'yearly_trend_lineplot_{prefix}.png')
    _plot_lineplot(years, mat, line_path, compiler_name)

    # Report annual totals for verification
    print(f'  Year-by-year totals ({compiler_name}, classified only):')
    for year in years:
        yc = counts.get(year, {})
        classified = sum(yc.get(c, 0) for c in REAL_CATEGORIES)
        total = sum(yc.values())
        print(f'    {year}: classified={classified:>5d} '
              f'total={total:>5d} '
              f'(covered {(100.0*classified/total) if total else 0.0:.1f}%)')

    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--start-year', type=int, default=2016)
    parser.add_argument('--end-year', type=int, default=2025)
    args = parser.parse_args()

    _run('GCC', 'dataset_full/gcc',
         classify_instances_by_keywords, 'gcc',
         args.start_year, args.end_year)
    _run('LLVM', 'dataset_full/llvm',
         classify_llvm_instances_by_labels, 'llvm',
         args.start_year, args.end_year)


if __name__ == '__main__':
    main()
