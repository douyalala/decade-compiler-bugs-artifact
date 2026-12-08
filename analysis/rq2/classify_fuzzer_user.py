"""Classify bugs using fuzzing markers in reporter identities and report text.

Marker rules:

  1. Reporter identity marker:
     - GCC reporter keys (source and evidence scope: common/reporter-sources.md):
         Zhendong Su, Chengnian Sun, Qirun Zhang,
         Vsevolod Livinskii, John Regehr, Zdenek Sojka
     - LLVM reporters (GitHub handles):
         zhendongsu, regehr
     Reporter is the Commenter field of the FIRST real comment
     (comment ID 'c0' for GCC or 'body' for LLVM; comment ID
     'title' is the bug title, not a real comment).
     Matching is case-insensitive on trimmed strings.

  2. Keyword match on the bug title + all comment texts:
     - Case-insensitive tool names: csmith, yarpgen, randprog, dcefuzz
     - Case-sensitive tokens: EMI, SPE (to avoid emit/speculation)
     - Case-insensitive phrases: fuzz(word variants), 'randomly generated'

  3. Published issue-level attribution in discovery_sources.json. LLVM Bugzilla
     keys are resolved using verified unique migration-header mappings.

A bug is fuzzer-found if any signal fires; otherwise non-fuzzer-marked.

Dataset-Full is classified directly. Dataset-Patch labels are joined from
Dataset-Full by normalized tracker ID.

Outputs in results/rq2:

  - fuzzer_user_classification_full.json
      per-bug records: [{compiler, instance_id, is_fuzzer,
                         matched_by(reporter|text|both|registry), reporter, registry_keys,
                         keyword_hit, fix_commit}]
      based on Dataset-Full.
  - fuzzer_user_classification_patch.json
      same shape but for Dataset-Patch, populated by tracker ID lookup
      into the Dataset-Full result.
  - fuzzer_user_summary.csv
      compiler, dataset (Full/Patch), total, fuzzer_count, fuzzer_pct.

"""

import csv
import glob
import json
import os
import sys
from collections import Counter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(SCRIPT_DIR)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from common.loaders import load_instances  # noqa: E402
from common.fuzzer_markers import match_fuzzing_markers  # noqa: E402
from common.paths import DATA_ROOT, result_dir  # noqa: E402

DATASET_ROOT = str(DATA_ROOT)
OUTPUT_DIR = str(result_dir('rq2'))
os.makedirs(OUTPUT_DIR, exist_ok=True)


def _load_dataset(subdir):
    pattern = os.path.join(DATASET_ROOT, subdir, '*.json')
    shards = sorted(glob.glob(pattern))
    if not shards:
        raise FileNotFoundError(f'No JSON files under {pattern}')
    instances = []
    for shard in shards:
        instances.extend(load_instances(shard))
    return instances


def _reporter_of(instance):
    """Return the reporter name of the first real comment, or '' if none.

    Skips the synthetic 'title' entry (which duplicates the bug title as
    text and carries the reporter as commenter for GCC but a placeholder
    for LLVM); returns the Commenter of the next entry (`c0` for GCC or
    `body` for LLVM).
    """
    for c in instance.get('comment_details') or []:
        cid = (c.get('ID') or '').strip().lower()
        if cid == 'title':
            continue
        return (c.get('Commenter') or '').strip()
    return ''


def _text_bundle(instance):
    """Concatenate bug title and every comment text into a single string.

    Used for keyword matching so that the regexes are applied once per bug.
    """
    parts = [instance.get('summary') or '']
    for c in instance.get('comment_details') or []:
        t = c.get('Text')
        if t:
            parts.append(t)
    return '\n'.join(parts)


def classify_full(instances, compiler):
    """Classify Dataset-Full instances.  Returns a list of records with
    fields: {instance_id, is_fuzzer, matched_by, reporter, keyword_hit,
             fix_commit}."""
    with open(os.path.join(SRC_DIR, 'common', 'discovery_sources.json'), encoding='utf-8') as fp:
        registry = json.load(fp)
    records = []
    for inst in instances:
        reporter = _reporter_of(inst)
        text = _text_bundle(inst)
        match = match_fuzzing_markers(compiler, reporter, text)
        number = str(inst['instance_id']).removeprefix('issue-')
        keys = ['gcc:' + number] if compiler == 'gcc' else ['llvm-gh:' + number]
        legacy = registry['github_to_bugzilla'].get(number)
        if compiler == 'llvm' and legacy:
            keys.append('llvm-bz:' + legacy)
        sources = [key for key in keys if key in registry['issues']]
        records.append({
            'instance_id': inst.get('instance_id'),
            'is_fuzzer': bool(match['is_fuzzer'] or sources),
            'registry_keys': sources,
            'matched_by': match['matched_source'] or ('registry' if sources else ''),
            'reporter': reporter,
            'identity_marker': match['identity_marker'],
            'keyword_hit': match['text_marker'],
            'fix_commit': inst.get('fix_commit'),
        })
    return records


def classify_patch_from_full(patch_instances, full_records):
    """Transfer labels for the same tracker issue, including repeated Patch rows."""
    by_id = {r['instance_id']: r for r in full_records}
    out = []
    missing = 0
    for inst in patch_instances:
        fix = inst.get('fix_commit')
        issue = str(inst['instance_id']).removeprefix('gcc-').removeprefix('llvm-')
        src = by_id.get(issue)
        if src is None:
            missing += 1
            out.append({
                'instance_id': inst.get('instance_id'),
                'is_fuzzer': False,
                'matched_by': '',
                'reporter': '',
                'keyword_hit': '',
                'fix_commit': fix,
                'source': 'missing',
                'registry_keys': [],
            })
        else:
            out.append({
                'instance_id': inst.get('instance_id'),
                'is_fuzzer': src['is_fuzzer'],
                'matched_by': src['matched_by'],
                'reporter': src['reporter'],
                'keyword_hit': src['keyword_hit'],
                'fix_commit': fix,
                'source': 'linked',
                'registry_keys': src['registry_keys'],
            })
    if missing:
        print(f'  WARNING: {missing} Dataset-Patch bugs had no matching '
              f'Dataset-Full tracker ID; conservatively marked non-fuzzer-marked.')
    return out


def _summarise(records, compiler, dataset_label):
    fuzzer_records = [r for r in records if r['is_fuzzer']]
    n = len(records)
    fz = len(fuzzer_records)
    return {
        'compiler': compiler,
        'dataset': dataset_label,
        'total': n,
        'fuzzer_count': fz,
        'user_count': n - fz,
        'fuzzer_pct': (100.0 * fz / n) if n else 0.0,
        'matched_by_reporter': sum(1 for r in fuzzer_records if r['matched_by'] in ('reporter', 'both')),
        'matched_by_keyword': sum(1 for r in fuzzer_records if r['matched_by'] in ('text', 'both')),
    }


def _print_top_reporters(records, compiler, dataset_label, top_n=10):
    reporters = Counter()
    for r in records:
        if r['is_fuzzer'] and r['reporter']:
            reporters[r['reporter']] += 1
    if not reporters:
        return
    print(f'  Top fuzzer-attributed reporters in {compiler} {dataset_label}:')
    for reporter, cnt in reporters.most_common(top_n):
        print(f'    {reporter!r:40s}  {cnt}')


def main():
    gcc_full = _load_dataset('dataset_full/gcc')
    gcc_patch = _load_dataset('dataset_patch/gcc')
    llvm_full = _load_dataset('dataset_full/llvm')
    llvm_patch = _load_dataset('dataset_patch/llvm')

    gcc_full_records = classify_full(gcc_full, 'gcc')
    llvm_full_records = classify_full(llvm_full, 'llvm')
    gcc_patch_records = classify_patch_from_full(gcc_patch, gcc_full_records)
    llvm_patch_records = classify_patch_from_full(llvm_patch, llvm_full_records)

    summaries = [
        _summarise(gcc_full_records, 'GCC', 'Full'),
        _summarise(gcc_patch_records, 'GCC', 'Patch'),
        _summarise(llvm_full_records, 'LLVM', 'Full'),
        _summarise(llvm_patch_records, 'LLVM', 'Patch'),
    ]

    # -- Console report
    print('\n=== Fuzzer/User classification summary ===')
    for s in summaries:
        print(f"  {s['compiler']:>4s} {s['dataset']:>5s}: total={s['total']:>6d}  "
              f"fuzzer={s['fuzzer_count']:>4d} ({s['fuzzer_pct']:5.2f}%)  "
              f"user={s['user_count']:>6d}   "
              f"(reporter-hit={s['matched_by_reporter']}, keyword-hit={s['matched_by_keyword']})")

    _print_top_reporters(gcc_full_records, 'GCC', 'Full')
    _print_top_reporters(llvm_full_records, 'LLVM', 'Full')

    # -- CSV summary
    csv_path = os.path.join(OUTPUT_DIR, 'fuzzer_user_summary.csv')
    with open(csv_path, 'w', encoding='utf-8', newline='') as fp:
        w = csv.writer(fp)
        w.writerow(['compiler', 'dataset', 'total', 'fuzzer_count',
                    'user_count', 'fuzzer_pct',
                    'matched_by_reporter', 'matched_by_keyword'])
        for s in summaries:
            w.writerow([s['compiler'], s['dataset'], s['total'],
                        s['fuzzer_count'], s['user_count'],
                        f"{s['fuzzer_pct']:.2f}",
                        s['matched_by_reporter'], s['matched_by_keyword']])
    print(f'\nwrote {csv_path}')

    # -- Per-bug JSONs for downstream scripts
    full_json = {
        'GCC': gcc_full_records,
        'LLVM': llvm_full_records,
    }
    patch_json = {
        'GCC': gcc_patch_records,
        'LLVM': llvm_patch_records,
    }
    full_path = os.path.join(OUTPUT_DIR, 'fuzzer_user_classification_full.json')
    with open(full_path, 'w', encoding='utf-8') as fp:
        json.dump(full_json, fp)
    print(f'wrote {full_path}')

    patch_path = os.path.join(OUTPUT_DIR, 'fuzzer_user_classification_patch.json')
    with open(patch_path, 'w', encoding='utf-8') as fp:
        json.dump(patch_json, fp)
    print(f'wrote {patch_path}')


if __name__ == '__main__':
    main()
