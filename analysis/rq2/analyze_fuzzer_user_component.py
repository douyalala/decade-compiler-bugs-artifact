#!/usr/bin/env python3
"""Compare component distributions for fuzzer-found and non-fuzzer-marked bugs.

The analysis reads Dataset-Full and the per-bug marker classification, then
writes compiler-specific CSV tables and statistical summaries to
``results/rq2``.
"""
import json, glob, os, sys, csv, math
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
from common.component_keyword_analysis import is_llvm_component  # noqa: E402
from common.paths import GCC_FULL_DIR, LLVM_FULL_DIR, RESULTS_ROOT, result_dir  # noqa: E402

import numpy as np
from scipy.stats import chi2_contingency

GCC_DIR = str(GCC_FULL_DIR)
LLVM_DIR = str(LLVM_FULL_DIR)
RESULT_SUBDIR = os.environ.get('DECADE_BUGS_RESULT_SUBDIR', 'rq2')
OUT = str(result_dir(RESULT_SUBDIR))
CLASSIF = str(RESULTS_ROOT / RESULT_SUBDIR / 'fuzzer_user_classification_full.json')
os.makedirs(OUT, exist_ok=True)


def load_all(directory):
    out = []
    for f in sorted(glob.glob(os.path.join(directory, '*.json'))):
        out.extend(json.load(open(f)))
    return out


def load_classification():
    d = json.load(open(CLASSIF))
    gcc = {r['instance_id']: bool(r['is_fuzzer']) for r in d['GCC']}
    llvm = {r['instance_id']: bool(r['is_fuzzer']) for r in d['LLVM']}
    return gcc, llvm


def cramers_v(chi2, n, r, c):
    denom = n * (min(r, c) - 1)
    if denom <= 0:
        return 0.0
    return math.sqrt(chi2 / denom)


def compute(bugs, is_fuzzer_map, get_components, top_n=10, min_group_count=30):
    """Return per-component crosstab, chi-square on the full contingency."""
    # Assign each bug's components. For GCC, one component per bug.
    # For LLVM, multiple components possible per bug; treat each occurrence
    # as one contribution (typical for lift-style analysis).
    comp_counts_fuzzer = Counter()
    comp_counts_user = Counter()
    n_fuzzer = 0
    n_user = 0
    for b in bugs:
        iid = b.get('instance_id', '')
        fz = is_fuzzer_map.get(iid, False)
        if fz:
            n_fuzzer += 1
        else:
            n_user += 1
        for c in get_components(b):
            if fz:
                comp_counts_fuzzer[c] += 1
            else:
                comp_counts_user[c] += 1

    # Union of components with enough coverage
    all_comps = set(comp_counts_fuzzer) | set(comp_counts_user)
    filtered = [c for c in all_comps
                if (comp_counts_fuzzer[c] + comp_counts_user[c]) >= min_group_count]
    # Build contingency table across ALL components with sufficient count.
    rows = []
    for c in filtered:
        rows.append([comp_counts_fuzzer[c], comp_counts_user[c]])
    contingency = np.array(rows) if rows else np.zeros((1, 2))

    if contingency.size and contingency.sum() > 0:
        chi2, p, dof, expected = chi2_contingency(contingency)
        v = cramers_v(chi2, contingency.sum(), *contingency.shape)
    else:
        chi2, p, dof, v = 0.0, 1.0, 0, 0.0

    # Sort components by total count desc; report top N
    rows_out = []
    for c in sorted(all_comps, key=lambda x: (-(comp_counts_fuzzer[x] + comp_counts_user[x]), x)):
        f = comp_counts_fuzzer[c]
        u = comp_counts_user[c]
        fz_share = f / n_fuzzer if n_fuzzer else 0
        us_share = u / n_user if n_user else 0
        lift = (fz_share / us_share) if us_share > 0 else float('inf') if f > 0 else 0
        rows_out.append({
            'component': c,
            'fuzzer_count': f,
            'user_count': u,
            'fuzzer_pct': round(fz_share * 100, 3),
            'user_pct': round(us_share * 100, 3),
            'lift': (round(lift, 3) if math.isfinite(lift) else None),
        })

    return {
        'n_fuzzer': n_fuzzer,
        'n_user': n_user,
        'rows': rows_out,
        'chi2': float(chi2),
        'p_value': float(p),
        'dof': int(dof),
        'cramers_v': float(v),
        'components_in_test': sorted(filtered),
    }


def gcc_components(b):
    return [b.get('component') or 'unknown']


def llvm_components_level1(b):
    labels = b.get('label') or []
    if not isinstance(labels, list):
        return []
    comps = set()
    for lbl in labels:
        if isinstance(lbl, str) and is_llvm_component(lbl):
            comps.add(lbl.split(':')[0])
    return list(comps) if comps else []


def save_csv(rows, path, header=None):
    if not rows:
        return
    if header is None:
        header = list(rows[0].keys())
    with open(path, 'w', newline='') as fp:
        w = csv.DictWriter(fp, fieldnames=header, lineterminator='\n')
        w.writeheader()
        for r in rows:
            w.writerow(r)


def main():
    gcc = load_all(GCC_DIR)
    llvm = load_all(LLVM_DIR)
    gcc_cls, llvm_cls = load_classification()

    gcc_res = compute(gcc, gcc_cls, gcc_components, min_group_count=30)
    llvm_res = compute(llvm, llvm_cls, llvm_components_level1, min_group_count=30)

    save_csv(gcc_res['rows'], os.path.join(OUT, 'fuzzer_user_component_gcc.csv'))
    save_csv(llvm_res['rows'], os.path.join(OUT, 'fuzzer_user_component_llvm.csv'))

    stats = {
        'gcc': {
            'n_fuzzer': gcc_res['n_fuzzer'],
            'n_user': gcc_res['n_user'],
            'chi2': gcc_res['chi2'],
            'p_value': gcc_res['p_value'],
            'dof': gcc_res['dof'],
            'cramers_v': gcc_res['cramers_v'],
            'components_in_test': gcc_res['components_in_test'],
        },
        'llvm': {
            'n_fuzzer': llvm_res['n_fuzzer'],
            'n_user': llvm_res['n_user'],
            'chi2': llvm_res['chi2'],
            'p_value': llvm_res['p_value'],
            'dof': llvm_res['dof'],
            'cramers_v': llvm_res['cramers_v'],
            'components_in_test': llvm_res['components_in_test'],
        }
    }
    with open(os.path.join(OUT, 'fuzzer_user_component_stats.json'), 'w') as fp:
        json.dump(stats, fp, indent=2)

    def report(name, res):
        print(f'== {name} ==')
        print(f'  n_fuzzer={res["n_fuzzer"]}  n_user={res["n_user"]}')
        print(f'  chi2={res["chi2"]:.2f}  p={res["p_value"]:.2e}  '
              f'dof={res["dof"]}  V={res["cramers_v"]:.3f}')
        print(f'  {"component":22s} {"fuzz_ct":>7s} {"user_ct":>7s} '
              f'{"fuzz%":>7s} {"user%":>7s} {"lift":>6s}')
        for r in res['rows'][:12]:
            lift = r['lift'] if r['lift'] is not None else 'inf'
            print(f'  {r["component"]:22s} {r["fuzzer_count"]:>7d} '
                  f'{r["user_count"]:>7d} {r["fuzzer_pct"]:>7.2f} '
                  f'{r["user_pct"]:>7.2f} {str(lift):>6s}')

    report('GCC', gcc_res)
    print()
    report('LLVM', llvm_res)


if __name__ == '__main__':
    main()
