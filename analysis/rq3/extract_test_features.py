#!/usr/bin/env python3
# Data source: Dataset-Patch (Dataset-Patch)
# Produces:
#   test_features_gcc.jsonl / test_features_llvm.jsonl (per-bug OPT/LANG/DIR tokens)
#   token_coverage.csv (compiler x dimension x coverage%)
#   token_vocab.json (compiler x dimension x top-30 tokens + vocab size)
import json, glob, os, sys, csv
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.dirname(HERE)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)
from common.fingerprint.gcc_structured_features import extract_structured_features  # noqa: E402
from common.fingerprint.llvm_structured_features import extract_llvm_structured_features  # noqa: E402
from common.paths import GCC_PATCH_DIR, LLVM_PATCH_DIR, result_dir  # noqa: E402


def to_common_fields(sf):
    """Coerce either StructuredFeatures or LlvmStructuredFeatures into three
    parallel lists so downstream logic is compiler-agnostic."""
    return (list(sf.option_tokens),
            [t for t in sf.lang_tokens if not t.startswith('SUITE_')],
            list(sf.directive_tokens))

GCC_DIR = str(GCC_PATCH_DIR)
LLVM_DIR = str(LLVM_PATCH_DIR)
OUT = str(result_dir('rq3'))
os.makedirs(OUT, exist_ok=True)


def load_all(directory):
    out = []
    for f in sorted(glob.glob(os.path.join(directory, '*.json'))):
        out.extend(json.load(open(f)))
    return out


def process(name, bugs, out_jsonl, extractor):
    opt_c, lang_c, dir_c = Counter(), Counter(), Counter()
    opt_bugs = lang_bugs = dir_bugs = any_bugs = 0
    total = len(bugs)
    n_opt_tokens, n_lang_tokens, n_dir_tokens = 0, 0, 0
    with open(out_jsonl, 'w') as fp:
        for b in bugs:
            sf = extractor(b.get('test_patch', ''))
            opts, langs, dirs = to_common_fields(sf)
            if opts:
                opt_bugs += 1
                n_opt_tokens += len(opts)
                for t in opts:
                    opt_c[t] += 1
            if langs:
                lang_bugs += 1
                n_lang_tokens += len(langs)
                for t in langs:
                    lang_c[t] += 1
            if dirs:
                dir_bugs += 1
                n_dir_tokens += len(dirs)
                for t in dirs:
                    dir_c[t] += 1
            if opts or langs or dirs:
                any_bugs += 1
            fp.write(json.dumps({
                'instance_id': b['instance_id'],
                'opt_tokens': opts,
                'lang_tokens': langs,
                'oracle_tokens': dirs,
            }) + '\n')
    return {
        'total_bugs': total,
        'opt_coverage_bugs': opt_bugs,
        'lang_coverage_bugs': lang_bugs,
        'oracle_coverage_bugs': dir_bugs,
        'any_coverage_bugs': any_bugs,
        'opt_pct': round(opt_bugs / total * 100, 2),
        'lang_pct': round(lang_bugs / total * 100, 2),
        'oracle_pct': round(dir_bugs / total * 100, 2),
        'any_pct': round(any_bugs / total * 100, 2),
        'opt_vocab': len(opt_c),
        'lang_vocab': len(lang_c),
        'oracle_vocab': len(dir_c),
        'avg_opt_per_bug_when_present': round(n_opt_tokens / max(opt_bugs, 1), 2),
        'avg_lang_per_bug_when_present': round(n_lang_tokens / max(lang_bugs, 1), 2),
        'avg_oracle_per_bug_when_present': round(n_dir_tokens / max(dir_bugs, 1), 2),
        'top_opt': opt_c.most_common(30),
        'top_lang': lang_c.most_common(30),
        'top_oracle': dir_c.most_common(30),
    }


def main():
    gcc = load_all(GCC_DIR)
    llvm = load_all(LLVM_DIR)
    gcc_s = process('GCC', gcc, os.path.join(OUT, 'test_features_gcc.jsonl'),
                    extract_structured_features)
    llvm_s = process('LLVM', llvm, os.path.join(OUT, 'test_features_llvm.jsonl'),
                     extract_llvm_structured_features)

    with open(os.path.join(OUT, 'token_coverage.csv'), 'w', newline='') as fp:
        w = csv.writer(fp)
        w.writerow(['compiler', 'dimension', 'coverage_bugs', 'total_bugs',
                    'coverage_pct', 'vocab_size', 'avg_tokens_per_bug_when_present'])
        for cname, s in [('GCC', gcc_s), ('LLVM', llvm_s)]:
            w.writerow([cname, 'compiler_options', s['opt_coverage_bugs'],
                        s['total_bugs'], s['opt_pct'], s['opt_vocab'],
                        s['avg_opt_per_bug_when_present']])
            w.writerow([cname, 'language_features', s['lang_coverage_bugs'],
                        s['total_bugs'], s['lang_pct'], s['lang_vocab'],
                        s['avg_lang_per_bug_when_present']])
            w.writerow([cname, 'test_oracles', s['oracle_coverage_bugs'],
                        s['total_bugs'], s['oracle_pct'], s['oracle_vocab'],
                        s['avg_oracle_per_bug_when_present']])
            w.writerow([cname, 'any', s['any_coverage_bugs'], s['total_bugs'],
                        s['any_pct'], '-', '-'])

    with open(os.path.join(OUT, 'token_vocab.json'), 'w') as fp:
        json.dump({'GCC': gcc_s, 'LLVM': llvm_s}, fp, indent=2)

    complete = {}
    for compiler in ('gcc', 'llvm'):
        counters = {'compiler_options': Counter(), 'language_features': Counter(), 'test_oracles': Counter()}
        with open(os.path.join(OUT, f'test_features_{compiler}.jsonl')) as fp:
            for line in fp:
                row = json.loads(line)
                counters['compiler_options'].update(set(row['opt_tokens']))
                counters['language_features'].update(set(row['lang_tokens']))
                counters['test_oracles'].update(set(row['oracle_tokens']))
        complete[compiler.upper()] = {
            dimension: [{'token': token, 'bug_count': count} for token, count in counter.most_common()]
            for dimension, counter in counters.items()
        }
    with open(os.path.join(OUT, 'token_vocabulary_complete.json'), 'w') as fp:
        json.dump(complete, fp, indent=2)

    print('[GCC]', {k: v for k, v in gcc_s.items() if not k.startswith('top_')})
    print('[LLVM]', {k: v for k, v in llvm_s.items() if not k.startswith('top_')})
    print('Done. Outputs in', OUT)


if __name__ == '__main__':
    main()
