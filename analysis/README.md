# Analysis

Run scripts from the repository root. Shared code is in `common/`; analysis
outputs are written to the matching directory under `results/`.

## RQ1

| Script | Output |
|---|---|
| `rq1/analyze_symptoms_full.py` | Symptom distributions and donut charts |
| `rq1/analyze_yearly_trends.py` | Annual symptom trends |
| `rq1/analyze_correctness_scope.py` | Correctness-scope breakdown |
| `rq1/compute_lifecycle_full.py` | T1–T4 per-bug intervals and summaries |
| `rq1/compare_sun_2016.py` | Lifecycle comparison with Sun et al. |
| `rq1/analyze_metadata_component_hotspots.py` | Component-conditioned fix-file hotspots |
| `rq1/fix_function_count.py` | Fix files, functions, and changed lines |

## RQ2

| Script | Output |
|---|---|
| `rq2/classify_fuzzer_user.py` | Fuzzing-marker classifications |
| `rq2/analyze_symptom_priority_fuzzer_user.py` | Symptom and priority comparisons |
| `rq2/analyze_fuzzer_user_lifecycle.py` | Lifecycle comparisons |
| `rq2/analyze_fuzzer_user_component.py` | Component comparisons |

The classifier applies one fuzzing-marker vocabulary to reporter identities
and report text. A report is `fuzzer-found` when any marker matches; otherwise
it is `non-fuzzer-marked`.

## RQ3

| Script | Output |
|---|---|
| `rq3/extract_test_features.py` | Structured test fingerprints and coverage |
| `rq3/compute_lift.py` | Option, language, and oracle lift tables |

## RQ4

| Script | Output |
|---|---|
| `rq4/run_bm25s_fl.py` | BM25 file-localization experiments |
| `rq4/generate_bm25s_tables.py` | LaTeX localization tables |
| `rq4/analyze_lifecycle_localization.py` | Lifecycle-stratified localization results |

For example, run one script with:

```bash
uv run python analysis/rq1/analyze_symptoms_full.py
```

Use `run_all.py` to satisfy cross-analysis dependencies automatically.
