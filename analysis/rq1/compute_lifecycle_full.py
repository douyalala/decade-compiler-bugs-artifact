#!/usr/bin/env python3
"""Compute per-bug T1, T2, T3, and T4 lifecycle timestamps.

T1 is the earliest GCC or LLVM release in `known_to_fail`; T2 is report creation; T3
is the first PELT/BIC comment-acceleration point; and T4 is obtained from the
linked Dataset-Patch fix time, a close-event comment, or the last comment.
CSV records and JSON summaries are written to ``results/rq1``.
"""

import argparse
import glob
import json
import os
import re
import sys
from datetime import datetime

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
    GCC_FULL_DIR, GCC_PATCH_DIR, LLVM_FULL_DIR, LLVM_PATCH_DIR, RESULTS_ROOT,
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

# ---- Path-B close-event text patterns ----
# Match on Text of a comment. Anchored on beginnings/near-beginnings so we
# skip mentions of "not fixed" or "fixed in some other patch" false positives.
CLOSE_PATTERNS_GCC = [
    re.compile(r'^\s*fixed\b', re.IGNORECASE),
    re.compile(r'^\s*fixed by\b', re.IGNORECASE),
    re.compile(r'^\s*fixed in\b', re.IGNORECASE),
    re.compile(r'^\s*fixed on\b', re.IGNORECASE),
    re.compile(r'^\s*closing\b', re.IGNORECASE),
    re.compile(r'^\s*resolving\b', re.IGNORECASE),
    re.compile(r'^\s*resolved\b', re.IGNORECASE),
    # "*** Bug 12345 has been marked as a duplicate of this bug. ***" — not a fix event
    # so we don't match on it here.
]

CLOSE_PATTERNS_LLVM = [
    re.compile(r'^\s*fixed\b', re.IGNORECASE),
    re.compile(r'^\s*fixed by\b', re.IGNORECASE),
    re.compile(r'^\s*fixed in\b', re.IGNORECASE),
    re.compile(r'^\s*this should be fixed\b', re.IGNORECASE),
    re.compile(r'^\s*closing\b', re.IGNORECASE),
    re.compile(r'^\s*resolving\b', re.IGNORECASE),
    re.compile(r'^\s*resolved\b', re.IGNORECASE),
    re.compile(r'^\s*i\'ve reverted\b', re.IGNORECASE),  # revert commit ≈ close
]

# Known GCC and LLVM commit-bot identities provide strong close signals.
GCC_COMMIT_COMMENTERS = {
    'GCC Commits', 'cvs-commit at gcc dot gnu dot org', 'cvs-commit',
}
LLVM_BOT_COMMENTERS = {'llvmbot'}


def find_close_event_time(comment_details, compiler_type):
    """
    Path B: find the earliest comment that looks like a *closing/fixed* event
    within the last stretch of the discussion. Returns a datetime or None.
    """
    if not comment_details:
        return None

    parsed = []
    for c in comment_details:
        t = parse_datetime(c.get('Time'))
        if t is None:
            continue
        commenter = (c.get('Commenter') or '').strip()
        text = c.get('Text') or ''
        parsed.append((t, commenter, text))
    if not parsed:
        return None
    parsed.sort(key=lambda x: x[0])

    close_patterns = (CLOSE_PATTERNS_GCC if compiler_type == 'gcc'
                      else CLOSE_PATTERNS_LLVM)
    commit_commenters = (GCC_COMMIT_COMMENTERS if compiler_type == 'gcc'
                         else LLVM_BOT_COMMENTERS)

    # The close event, if present, is typically among the LAST few comments.
    # Scan from the end backward to find the most recent close-like signal.
    for i in range(len(parsed) - 1, -1, -1):
        t, commenter, text = parsed[i]
        if commenter in commit_commenters:
            return t
        for rx in close_patterns:
            if rx.search(text):
                return t
    return None


def load_shards(directory):
    """Load and concatenate all shards in a Dataset directory."""
    all_bugs = []
    for f in sorted(glob.glob(os.path.join(directory, '*.json'))):
        with open(f) as fh:
            all_bugs.extend(json.load(fh))
    return all_bugs


def build_fix_commit_t4_map(patch_bugs, compiler_type):
    """
    Path A source: build {fix_commit -> t4 datetime} from Dataset-Patch bugs.
    """
    m = {}
    for b in patch_bugs:
        fc = b.get('fix_commit')
        if not fc:
            continue
        if compiler_type == 'gcc':
            ts = parse_datetime(b.get('last_fix_at'))
        else:
            ts = parse_datetime(b.get('fix_at'))
        if ts is None:
            continue
        # If multiple Dataset-Patch bugs share the same fix_commit, keep the
        # earliest ts (they should agree, but this stays deterministic).
        prev = m.get(fc)
        if prev is None or ts < prev:
            m[fc] = ts
    return m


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


def compute_one_compiler(compiler_type, full_bugs, patch_bugs,
                        regression_cache, fuzzer_map, limit=None):
    """
    For a single compiler, walk every Dataset-Full bug and compute
    (T1, T2, T3, T4, T4-source, phases, metadata).
    """
    version_map = build_gcc_version_map() if compiler_type == 'gcc' else build_llvm_version_map()
    fix_commit_map = build_fix_commit_t4_map(patch_bugs, compiler_type)

    if limit is not None:
        full_bugs = full_bugs[:limit]

    rows = []
    t3_valid_count = 0
    t4_source_counter = {'A': 0, 'B': 0, 'C': 0, 'missing': 0}
    t1_count = 0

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
        t3_is_valid = t3 is not None
        if t3_is_valid:
            t3_valid_count += 1
        # For phase computation, if T3 is missing, clamp to T2 (matches module).
        t3_for_phase = t3 if t3 is not None else t2

        # ---- T4 three-path fallback ----
        t4 = None
        t4_source = 'missing'
        fc = bug.get('fix_commit')
        if fc and fc in fix_commit_map:
            t4 = fix_commit_map[fc]
            t4_source = 'A'
        else:
            close_time = find_close_event_time(comment_details, compiler_type)
            if close_time is not None:
                t4 = close_time
                t4_source = 'B'
            else:
                # Path C: max comment time
                timestamps_all = extract_comment_timestamps(comment_details)
                if timestamps_all:
                    t4 = max(timestamps_all)
                    t4_source = 'C'
        t4_source_counter[t4_source] += 1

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
        if t1 is not None:
            t1_count += 1

        # ---- Phases ----
        t1_t2_days = None
        t2_t3_days = None
        t3_t4_days = None
        t2_t4_days = None
        t1_t4_days = None

        if t2 and t4 and t4 >= t2:
            t2_t4_days = (t4 - t2).total_seconds() / 86400.0
        if t2 and t3_is_valid and t3 >= t2:
            t2_t3_days = (t3 - t2).total_seconds() / 86400.0
        if t3_is_valid and t4 and t4 >= t3:
            t3_t4_days = (t4 - t3).total_seconds() / 86400.0
        if t1 and t2 and t1 <= t2:
            t1_t2_days = (t2 - t1).total_seconds() / 86400.0
        if t1 and t4 and t1 <= t4:
            t1_t4_days = (t4 - t1).total_seconds() / 86400.0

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
            'T3': t3.isoformat() if t3_is_valid else '',
            'T4': t4.isoformat() if t4 else '',
            't4_source': t4_source,
            'has_T1': t1 is not None,
            'has_valid_T3': t3_is_valid,
            'T1_T2_days': t1_t2_days,
            'T2_T3_days': t2_t3_days,
            'T3_T4_days': t3_t4_days,
            'T2_T4_days': t2_t4_days,
            'T1_T4_days': t1_t4_days,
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

    # ---- Coverage / summary ----
    total = len(df)
    t4_present = int((df['T4'] != '').sum())
    summary = {
        'compiler': compiler_type,
        'total_bugs': total,
        't1_available': t1_count,
        't1_coverage_pct': round(100.0 * t1_count / max(1, total), 2),
        't3_valid_count': t3_valid_count,
        't3_valid_pct': round(100.0 * t3_valid_count / max(1, total), 2),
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

    return df, summary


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
        print(f'Loading Dataset-Patch from {GCC_PATCH_DIR} ...')
        gcc_patch = load_shards(GCC_PATCH_DIR)
        print(f'  {len(gcc_patch)} bugs')
        gcc_df, gcc_summary = compute_one_compiler(
            'gcc', gcc_full, gcc_patch, reg_cache, fuzzer_map,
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
        print(f'Loading Dataset-Patch from {LLVM_PATCH_DIR} ...')
        llvm_patch = load_shards(LLVM_PATCH_DIR)
        print(f'  {len(llvm_patch)} bugs')
        llvm_df, llvm_summary = compute_one_compiler(
            'llvm', llvm_full, llvm_patch, reg_cache, fuzzer_map,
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
