#!/usr/bin/env python3
# Data source: Dataset-Patch (Dataset-Patch)
# Produces (per compiler):
#   lift_options_{gcc,llvm}.csv (options -> metadata component)
#   lift_lang_{gcc,llvm}.csv    (language features -> metadata component)
#   lift_oracles_{gcc,llvm}.csv (test oracles -> fix symptom category)
#   lift_summary.json (chi-square, p, Cramer's V, lift ranges per dimension x compiler)
import json, glob, os, sys, csv
from collections import Counter, defaultdict
import numpy as np
from scipy.stats import chi2_contingency

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
from common.symptom_outcomes import (  # noqa
    get_keyword_category_gcc, get_keyword_category_llvm)
from common.component_keyword_analysis import metadata_components  # noqa: E402
from common.paths import GCC_PATCH_DIR, LLVM_PATCH_DIR, result_dir  # noqa: E402

GCC_DIR = str(GCC_PATCH_DIR)
LLVM_DIR = str(LLVM_PATCH_DIR)
OUT = str(result_dir('rq3'))

MIN_TOKEN_COUNT = 20  # discard sparse tokens


def load_all(directory):
    out = []
    for f in sorted(glob.glob(os.path.join(directory, '*.json'))):
        out.extend(json.load(open(f)))
    return out


def load_features_map(jsonl_path):
    out = {}
    with open(jsonl_path) as fp:
        for line in fp:
            r = json.loads(line)
            out[r['instance_id']] = r
    return out


def compute_lift_pairs(bug_records, min_x_count=MIN_TOKEN_COUNT):
    """
    bug_records: list of (x_tokens_set, y_value) events. For LLVM component
    analyses, one bug can contribute multiple (bug, component) events.
    Returns: list of (x, y, count, P(y|x), P(y), lift), plus chi-square stats.
    """
    N = len(bug_records)
    y_counter = Counter()
    xy_counter = defaultdict(Counter)  # x -> Counter(y)
    x_counter = Counter()
    for xs, y in bug_records:
        if y is None:
            continue
        y_counter[y] += 1
        seen = set()
        for x in xs:
            if x in seen:
                continue
            seen.add(x)
            x_counter[x] += 1
            xy_counter[x][y] += 1
    # Filter tokens by count
    kept_x = {x for x, c in x_counter.items() if c >= min_x_count}
    # Filter y values with support >= min_x_count too (avoid tiny y buckets)
    kept_y = {y for y, c in y_counter.items() if c >= min_x_count}
    results = []
    for x in kept_x:
        cx = x_counter[x]
        for y in kept_y:
            cxy = xy_counter[x].get(y, 0)
            if cxy < 5:
                continue
            p_y = y_counter[y] / N
            p_y_given_x = cxy / cx
            lift = p_y_given_x / p_y if p_y > 0 else 0
            results.append({
                'x': x, 'y': y, 'count': cxy,
                'x_count': cx, 'y_count': y_counter[y],
                'p_y_given_x': round(p_y_given_x, 4),
                'p_y': round(p_y, 4),
                'lift': round(lift, 3),
            })
    results.sort(key=lambda r: -r['lift'])

    # Chi-square on full x-in-kept x y-in-kept contingency table
    x_index = {x: i for i, x in enumerate(sorted(kept_x))}
    y_index = {y: j for j, y in enumerate(sorted(kept_y))}
    table = np.zeros((len(kept_x), len(kept_y)), dtype=int)
    for x, yc in xy_counter.items():
        if x not in x_index:
            continue
        i = x_index[x]
        for y, c in yc.items():
            if y not in y_index:
                continue
            table[i, y_index[y]] = c
    chi2, p, dof, _ = chi2_contingency(table + 0.5)  # small smoothing to avoid zero rows
    n_total = int(table.sum())
    k = min(table.shape) - 1 if min(table.shape) > 1 else 1
    cramers_v = float(np.sqrt(chi2 / (n_total * k))) if n_total > 0 else 0.0

    return results, {
        'n_records': N,
        'x_vocab_after_filter': len(kept_x),
        'y_vocab_after_filter': len(kept_y),
        'chi2': float(chi2),
        'p_value': float(p),
        'dof': int(dof),
        'cramers_v': round(cramers_v, 4),
        'lift_min_among_top20': round(results[19]['lift'], 3) if len(results) >= 20 else None,
        'lift_max': round(results[0]['lift'], 3) if results else None,
    }


def write_csv(results, path, top_n=None):
    if top_n:
        results = results[:top_n]
    with open(path, 'w', newline='') as fp:
        w = csv.writer(fp, lineterminator='\n')
        w.writerow(['x_token', 'y_subsystem', 'count', 'x_count', 'y_count',
                    'p_y_given_x', 'p_y', 'lift'])
        for r in results:
            w.writerow([r['x'], r['y'], r['count'], r['x_count'], r['y_count'],
                        r['p_y_given_x'], r['p_y'], r['lift']])


def main():
    print('======= GCC =======')
    process_compiler('GCC', GCC_DIR, get_keyword_category_gcc)
    print('======= LLVM =======')
    process_compiler('LLVM', LLVM_DIR, get_keyword_category_llvm)


def process_compiler(name, data_dir, symptom_fn):
    bugs = load_all(data_dir)
    features = load_features_map(os.path.join(OUT,
        f'test_features_{name.lower()}.jsonl'))
    per_bug = {}
    for b in bugs:
        iid = b['instance_id']
        components = metadata_components(b, name.lower())
        sym = symptom_fn(b)
        per_bug[iid] = {'components': components, 'symptom': sym}
    opt_records, lang_records, oracle_records = [], [], []
    for iid, feat in features.items():
        labels = per_bug.get(iid)
        if not labels:
            continue
        # Treat every explicit (bug, component) assignment as one event. This
        # retains all developer-assigned LLVM component labels without
        # selecting a dominant component.
        for component in labels['components']:
            opt_records.append((set(feat['opt_tokens']), component))
            lang_records.append((set(feat['lang_tokens']), component))
        oracle_records.append((set(feat['oracle_tokens']), labels['symptom']))
    print(f'  bugs={len(bugs)}, assignment/symptom events with features:',
          sum(1 for r in opt_records if r[0]),
          sum(1 for r in lang_records if r[0]),
          sum(1 for r in oracle_records if r[0]))
    opt_res, opt_stats = compute_lift_pairs(opt_records)
    write_csv(opt_res, os.path.join(OUT, f'lift_options_{name.lower()}.csv'))
    lang_res, lang_stats = compute_lift_pairs(lang_records)
    write_csv(lang_res, os.path.join(OUT, f'lift_lang_{name.lower()}.csv'))
    oracle_res, oracle_stats = compute_lift_pairs(oracle_records)
    write_csv(oracle_res, os.path.join(OUT, f'lift_oracles_{name.lower()}.csv'))
    summary = {
        'compiler_options': opt_stats,
        'language_features': lang_stats,
        'test_oracles': oracle_stats,
    }
    summary_path = os.path.join(OUT, f'lift_summary_{name.lower()}.json')
    with open(summary_path, 'w') as fp:
        json.dump(summary, fp, indent=2)
    for k, v in summary.items():
        print(f'  {k}: chi2={v["chi2"]:.1f}, p={v["p_value"]:.2e}, '
              f'V={v["cramers_v"]}, lift_max={v["lift_max"]}, '
              f'x_vocab={v["x_vocab_after_filter"]}, y_vocab={v["y_vocab_after_filter"]}')
    print(f'  Top 5 options -> component:')
    for r in opt_res[:5]:
        print(f'    {r["x"]:35s} -> {r["y"]:25s} count={r["count"]:5d} lift={r["lift"]}')
    print(f'  Top 5 lang -> component:')
    for r in lang_res[:5]:
        print(f'    {r["x"]:35s} -> {r["y"]:25s} count={r["count"]:5d} lift={r["lift"]}')
    print(f'  Top 5 oracles -> symptom:')
    for r in oracle_res[:5]:
        print(f'    {r["x"]:35s} -> {r["y"]:25s} count={r["count"]:5d} lift={r["lift"]}')


if __name__ == '__main__':
    main()
