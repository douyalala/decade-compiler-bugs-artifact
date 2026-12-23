#!/usr/bin/env python3
"""Compute per-bug T1, T2, T3, and T4 lifecycle timestamps.

T1 is the earliest GCC or LLVM release in `known_to_fail`; T2 is report creation; T3
is the first detected acceleration of comment activity. T4 is the UTC committer
time of the linked Git object. Both stages require T2 <= T3 <= T4.
CSV records and JSON summaries are written to ``results/rq1``.
"""

import argparse
import csv
import glob
import json
import os
import re
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

# Make shared modules importable when the script is run directly.
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, '..'))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from common.time_interval_analysis import (
    parse_datetime,
    extract_comment_timestamps,
    get_first_acceleration_time,
    build_gcc_version_map,
    build_llvm_version_map,
    HAS_RUPTURES,
    classify_by_symptom_category_gcc,
    classify_by_symptom_category_llvm,
)
from common.component_keyword_analysis import is_llvm_component
from common.paths import (  # noqa: E402
    GCC_FULL_DIR, LLVM_FULL_DIR, RESULTS_ROOT,
    result_dir, DATA_ROOT,
)


# ---- T1 version normalization ----
# Accept common release spellings such as 5.4.0, 10.0, and 7.3.0.

def _iter_normalized_versions(raw):
    """Yield candidate keys to try in the GCC_VERSION_RELEASES map, in
    priority order (specific -> looser). Only the first match is used
    downstream, so ordering is what governs precision."""
    if not raw:
        return
    v = str(raw).strip()
    # As-is first (may hit dot-release such as "13.1")
    yield v

    parts = v.split('.')
    if len(parts) >= 3 and parts[-1] == '0':
        # "5.4.0" -> "5.4"
        yield '.'.join(parts[:-1])
    if len(parts) == 2 and parts[-1] == '0' and parts[0].isdigit():
        # "10.0" is a dev-branch marker for the upcoming major release.
        # Approximate T1 with the first .1 release of that major.
        yield f'{parts[0]}.1'
    # If a point release like "7.3" is missing, fall back to the
    # ".1" (major-branch start) so we still get a conservative T1.
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit() and parts[1] != '1':
        yield f'{parts[0]}.1'


def get_t1_from_regression_norm(known_to_fail, version_map):
    """Return earliest release date for any version in known_to_fail,
    with lenient normalization."""
    if not known_to_fail:
        return None
    earliest = None
    for raw in known_to_fail:
        for key in _iter_normalized_versions(raw):
            if key in version_map:
                dt = version_map[key]
                if earliest is None or dt < earliest:
                    earliest = dt
                break
    return earliest

# ---- Paths ----
OUTPUT_DIR = str(result_dir('rq1'))
RQ1_FUZZER_USER = str(RESULTS_ROOT / 'rq2' / 'fuzzer_user_classification_full.json')

def load_shards(directory):
    """Load and concatenate all shards in a Dataset directory."""
    all_bugs = []
    for f in sorted(glob.glob(os.path.join(directory, '*.json'))):
        with open(f) as fh:
            all_bugs.extend(json.load(fh))
    return all_bugs


def load_commits(compiler):
    """Return UTC timestamps for unique Git commits, including failed lookups."""
    commits = {}
    with (DATA_ROOT / 'lifecycle/git_commits.csv').open(newline='') as stream:
        for item in csv.DictReader(stream):
            if item['compiler'] != compiler:
                continue
            prefix, sha = item['fix_commit'], item['commit']
            if prefix in commits:
                raise ValueError(f'Duplicate lookup: {compiler} {prefix}')
            if item['committer_epoch']:
                if (not re.fullmatch('[0-9a-f]{40}', sha) or not sha.startswith(prefix.lower())
                        or item['lookup'] not in ('local', 'local_unique_commit', 'github', 'github_rest')):
                    raise ValueError(f'Invalid Git object: {compiler} {prefix}')
                # The other lifecycle timestamps are timezone-naive UTC.
                value = datetime.fromtimestamp(int(item['committer_epoch']), timezone.utc).replace(tzinfo=None)
            else:
                if sha or item['lookup'] not in ('not_found', 'noncommit', 'ambiguous'):
                    raise ValueError(f'Incomplete commit lookup: {compiler} {prefix}')
                value = None
            commits[prefix] = value
    return commits


def git_intervals(t1, t2, t3, t4):
    """Retain observations, including out-of-order dates, but mask invalid durations."""
    status = 'no_time' if t4 is None else 'before_creation' if t4 < t2 else 'valid'
    complete = t3 is not None and t4 is not None and t2 <= t3 <= t4

    def days(start, end):
        return (end - start).total_seconds() / 86400

    return {
        'T4': t4.isoformat() if t4 else '',
        't4_source': 'Git' if t4 else 'missing',
        't4_status': status,
        'valid_decomposition': complete,
        'T2_T3_days': days(t2, t3) if complete else None,
        'T3_T4_days': days(t3, t4) if complete else None,
        'T2_T4_days': days(t2, t4) if status == 'valid' else None,
        'T1_T4_days': days(t1, t4) if status == 'valid' and t1 and t1 <= t4 else None,
    }


def load_fuzzer_user_map():
    """Load per-bug fuzzing-marker labels."""
    if not os.path.exists(RQ1_FUZZER_USER):
        print(f'WARNING: {RQ1_FUZZER_USER} not found; is_fuzzer will be None.')
        return {'gcc': {}, 'llvm': {}}
    with open(RQ1_FUZZER_USER) as f:
        data = json.load(f)
    out = {'gcc': {}, 'llvm': {}}
    for c_key, c_lower in (('GCC', 'gcc'), ('LLVM', 'llvm')):
        for row in data.get(c_key, []):
            iid = str(row.get('instance_id', '')).strip()
            if not iid:
                continue
            out[c_lower][iid] = bool(row.get('is_fuzzer', False))
    return out


def compute_one_compiler(compiler_type, full_bugs,
                        regression_cache, fuzzer_map, limit=None):
    """
    For a single compiler, walk every Dataset-Full bug and compute
    (T1, T2, T3, T4, T4-source, phases, metadata).
    """
    version_map = build_gcc_version_map() if compiler_type == 'gcc' else build_llvm_version_map()
    commits = load_commits(compiler_type)

    if limit is not None:
        full_bugs = full_bugs[:limit]

    rows = []
    for bug in full_bugs:
        raw_id = str(bug.get('instance_id', '')).strip()
        if not raw_id:
            continue

        # T2 from created_at (date string for Dataset-Full)
        t2 = parse_datetime(bug.get('created_at'))

        # T3 via PELT/BIC on comment_details
        comment_details = bug.get('comment_details') or []
        t3 = None
        if comment_details:
            timestamps = extract_comment_timestamps(comment_details)
            if len(timestamps) >= 5:
                t3 = get_first_acceleration_time(timestamps)
        fc = bug['fix_commit']
        t4 = commits[fc]

        # T1 from GCC tracker metadata or LLVM release-binary experiments
        t1 = None
        if compiler_type == 'gcc':
            known_to_fail = bug.get('known_to_fail') or (
                regression_cache.get(raw_id, {}).get('known_to_fail')
            )
            if known_to_fail:
                t1 = get_t1_from_regression_norm(
                    known_to_fail, version_map)
        if compiler_type == 'llvm':
            record = regression_cache.get('llvm-' + raw_id.removeprefix('llvm-'), {})
            known = record.get('known_to_fail') or []
            t1 = min((version_map[v] for v in known if v in version_map), default=None)
        t1_t2_days = (t2 - t1).total_seconds() / 86400 if t1 and t1 <= t2 else None

        # ---- Metadata ----
        if compiler_type == 'gcc':
            component = bug.get('component') or 'unknown'
            keywords = bug.get('keywords') or []
            if not isinstance(keywords, list):
                keywords = []
            symptom = classify_by_symptom_category_gcc(keywords)
            # Use first symptom (multi-label first-match rule)
            symptom_first = symptom[0] if symptom else 'Uncategorized'
            priority = bug.get('priority') or ''
            labels = []
        else:
            labels = bug.get('label') or []
            if not isinstance(labels, list):
                labels = []
            symptom = classify_by_symptom_category_llvm(labels)
            symptom_first = symptom[0] if symptom else 'Uncategorized'
            keywords = []
            component = 'unknown'
            for lb in labels:
                if isinstance(lb, str) and is_llvm_component(lb):
                    component = lb.split(':')[0] if ':' in lb else lb
                    break
            priority = ''

        is_fuzzer = fuzzer_map.get(compiler_type, {}).get(raw_id)

        rows.append({
            'instance_id': raw_id,
            'T1': t1.isoformat() if t1 else '',
            'T2': t2.isoformat() if t2 else '',
            'T3': t3.isoformat() if t3 else '',
            'has_T1': t1 is not None,
            'has_valid_T3': t3 is not None,  # compatibility: detection only
            'T1_T2_days': t1_t2_days,
            **git_intervals(t1, t2, t3, t4),
            'component': component,
            'keywords': json.dumps(keywords) if keywords else '',
            'labels': json.dumps(labels) if labels else '',
            'symptom_category': symptom_first,
            'symptoms_all': json.dumps(symptom),
            'priority': priority,
            'is_fuzzer': is_fuzzer,
            'fix_commit': fc or '',
        })

    df = pd.DataFrame(rows)

    return df, summarize(compiler_type, df)


def summarize(compiler_type, df):
    total = len(df)
    detected = int(df['has_valid_T3'].sum())
    t1_count = int(df['has_T1'].sum())
    t4_present = int((df['T4'] != '').sum())
    t4_source_counter = {k: int((df['t4_source'] == k).sum()) for k in ('Git', 'missing')}
    summary = {
        'compiler': compiler_type,
        'total_bugs': total,
        't1_available': t1_count,
        't1_coverage_pct': round(100.0 * t1_count / total, 2),
        't3_detected_count': detected,
        't3_detected_pct': round(100.0 * detected / total, 2),
        'valid_decomposition_count': int(df['valid_decomposition'].sum()),
        't3_after_t4': int(((df.T3 > df.T4) & (df.T4 != '')).sum()),
        't3_without_t4': int(((df.T3 != '') & (df.T4 == '')).sum()),
        't4_status_counts': {k: int((df.t4_status == k).sum())
                             for k in ('valid', 'before_creation', 'no_time')},
        't4_present_count': t4_present,
        't4_present_pct': round(100.0 * t4_present / max(1, total), 2),
        't4_source_counts': t4_source_counter,
        't4_source_pct': {
            k: round(100.0 * v / max(1, total), 2)
            for k, v in t4_source_counter.items()
        },
    }

    def _stats(col):
        s = df[col].dropna()
        s = s[s >= 0]
        if s.empty:
            return {'n': 0, 'mean': None, 'median': None,
                    'p25': None, 'p75': None, 'max': None}
        return {
            'n': int(s.size),
            'mean': round(float(s.mean()), 2),
            'median': round(float(s.median()), 2),
            'p25': round(float(np.percentile(s, 25)), 2),
            'p75': round(float(np.percentile(s, 75)), 2),
            'max': round(float(s.max()), 2),
        }

    summary['phases'] = {
        'T1_T2': _stats('T1_T2_days'),
        'T2_T3': _stats('T2_T3_days'),
        'T3_T4': _stats('T3_T4_days'),
        'T2_T4': _stats('T2_T4_days'),
        'T1_T4': _stats('T1_T4_days'),
    }

    return summary


def main():
    parser = argparse.ArgumentParser(
        description='Compute T1/T2/T3/T4 lifecycle values for Dataset-Full.')
    parser.add_argument('--limit-gcc', type=int, default=None,
                        help='Limit GCC bugs (for smoke tests)')
    parser.add_argument('--limit-llvm', type=int, default=None,
                        help='Limit LLVM bugs (for smoke tests)')
    parser.add_argument('--skip-llvm', action='store_true',
                        help='Skip LLVM (small-sample only)')
    parser.add_argument('--skip-gcc', action='store_true',
                        help='Skip GCC (small-sample only)')
    args = parser.parse_args()
    if not HAS_RUPTURES:
        raise SystemExit("Install the declared ruptures dependency before computing lifecycle results.")

    # GCC regression-version fields are read from Dataset-Full.
    with (DATA_ROOT / 'llvm_t1' / 'llvm_regression.json').open() as handle:
        reg_cache = {r['instance_id']: r['regression'] for r in json.load(handle)}

    # ---- Load fuzzer/user classification ----
    fuzzer_map = load_fuzzer_user_map()
    print(f'Loaded fuzzer/user classification: '
          f'GCC={len(fuzzer_map["gcc"])} LLVM={len(fuzzer_map["llvm"])}')

    combined_summary = {}

    if not args.skip_gcc:
        print('\n=== GCC ===')
        print(f'Loading Dataset-Full from {GCC_FULL_DIR} ...')
        gcc_full = load_shards(GCC_FULL_DIR)
        print(f'  {len(gcc_full)} bugs')
        gcc_df, gcc_summary = compute_one_compiler(
            'gcc', gcc_full, reg_cache, fuzzer_map,
            limit=args.limit_gcc)
        csv_path = os.path.join(OUTPUT_DIR, 'time_intervals_full_gcc.csv')
        gcc_df.to_csv(csv_path, index=False)
        print(f'GCC CSV saved: {csv_path}  ({len(gcc_df)} rows)')
        combined_summary['gcc'] = gcc_summary
        print(json.dumps(gcc_summary, indent=2))

    if not args.skip_llvm:
        print('\n=== LLVM ===')
        print(f'Loading Dataset-Full from {LLVM_FULL_DIR} ...')
        llvm_full = load_shards(LLVM_FULL_DIR)
        print(f'  {len(llvm_full)} bugs')
        llvm_df, llvm_summary = compute_one_compiler(
            'llvm', llvm_full, reg_cache, fuzzer_map,
            limit=args.limit_llvm)
        csv_path = os.path.join(OUTPUT_DIR, 'time_intervals_full_llvm.csv')
        llvm_df.to_csv(csv_path, index=False)
        print(f'LLVM CSV saved: {csv_path}  ({len(llvm_df)} rows)')
        combined_summary['llvm'] = llvm_summary
        print(json.dumps(llvm_summary, indent=2))

    summary_path = os.path.join(OUTPUT_DIR, 'lifecycle_summary_full.json')
    with open(summary_path, 'w') as f:
        json.dump(combined_summary, f, indent=2)
    print(f'\nSummary saved: {summary_path}')


if __name__ == '__main__':
    main()
