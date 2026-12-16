# Discussion: human labels and the revised channel classification

`data/human-annotations` is the ground truth for the Discussion section: 240
reports (120 GCC, 120 LLVM) that the author read and labelled by hand. Each row
carries only three fields:

```json
{"id": "gcc-100157", "channel": "non-fuzzer", "symptom": "outside"}
```

`channel` is one of `fuzzer`, `likely-fuzzer`, `non-fuzzer`, `unknown`;
`symptom` is one of `Crash`, `Correctness`, `Miscompilation`, `Misoptimization`,
`Diagnostic`, `outside`. Nothing else belongs in the file: reviewer identity,
prompts, packet hashes and evidence pointers describe how the label was
produced, not what the label is.

The manuscript also reports a **revised** classifier that adds attributed
discoveries from the published literature to the marker-based prediction. It is
not stored as a table; it is rebuilt from `analysis/common/discovery_sources.json`
and the published labels in `results/rq2`.

## Pipeline

Run from the repository root, in this order:

```bash
python3 analysis/discussion/build_revised_labels.py      # revised labels
python3 analysis/discussion/evaluate_human_labels.py     # accuracy / recall / counts
python3 analysis/discussion/evaluate_symptom_labels.py   # six-way symptom confusion
python3 analysis/discussion/summarise_channels.py        # Full and Patch shares
DECADE_BUGS_RESULT_SUBDIR=discussion \
  python3 analysis/rq2/analyze_fuzzer_user_component.py  # component breakdown
DECADE_BUGS_RESULT_SUBDIR=discussion \
  python3 analysis/rq2/analyze_fuzzer_user_lifecycle.py  # lifecycle breakdown
DECADE_BUGS_RESULT_SUBDIR=discussion \
  python3 analysis/rq2/analyze_symptom_priority_fuzzer_user.py  # symptom and priority
python3 analysis/discussion/ablation_reporter.py         # reporter ablation
python3 analysis/discussion/coverage_counts.py           # label coverage
```

Everything lands in `results/discussion`; `results/rq2` keeps the published
numbers, so the two can be compared side by side. The three RQ2 scripts take
the subdirectory through `DECADE_BUGS_RESULT_SUBDIR` and otherwise run
unchanged; that is what allows the same code to score both label sets.

## Outputs

| File | Contents |
|---|---|
| `fuzzer_user_classification_full.json` | Revised per-issue labels, same schema as `results/rq2` |
| `human-label-metrics.json` | Four-way counts and 2×2 accuracy, recall, precision for both label sets |
| `human-label-decisions.jsonl` | Per-report author label, published label, revised label |
| `symptom-sample-metrics.json` | Confusion matrix of the symptom classifier against the author labels |
| `fuzzer_user_summary.csv` | Fuzzer share on Dataset-Full and Dataset-Patch |
| `ablation.json` | Scores with and without the reporter-identity feature |
| `symptom-comparisons.json` | Crash+Miscompilation share, raw and among classified reports |
| `coverage-counts.json` | Component and symptom label coverage per compiler |

## Conventions

- `matplotlib` is optional. The three RQ2 scripts that plot figures skip them
  when it is missing; every statistic is still written.
- Do not run `analysis/rq2/classify_fuzzer_user.py` with
  `DECADE_BUGS_RESULT_SUBDIR=discussion`: it would overwrite the revised label
  file with the published one. `summarise_channels.py` produces the summary
  table without touching the labels.
- Percentages are derived from counts in the outputs; nothing here is typed in
  by hand. A value that appears in the manuscript must be traceable to a field
  in one of these files.

## Dataset-Patch representativeness

Run from the artifact root with Python 3.10 or later. The script uses the
standard library and the supplied data, RQ1 intervals, and revised channel
labels. It requires no model downloads or classifier training.

```bash
python3 analysis/discussion/compare_datasets.py
```

The [comparison tables](../../results/discussion/representativeness/) cover
both compilers separately. To inspect every input record and the report
matches, add `--records --output-dir path/to/output`. This also produces
`full_reports.jsonl` and `patch_records.jsonl`, with the original shard,
zero-based array index, report ID, and fix commit.

- **Composition** counts the original records in each layer.
  The columns `full_n` and `patch_n` give counts in that layer's categories.
  The corresponding `*_denom` columns give denominators. `delta_pp` is
  Patch minus Full in percentage points, computed before rounding.
- **Retention** groups reports by their Full attributes. A report counts
  once if any Patch record matches its compiler and tracker ID. Only the
  compiler prefix is removed from the Patch ID. In `retention.csv`,
  `retention_pct` equals 100 times `retained_n` divided by `full_n`.
  The file includes overall and group-specific results.

| File | Measurement |
|---|---|
| `symptom.csv` | RQ1 single-category classification on each layer's own fields. The denominator includes Uncategorized. Only Full has a `summary` field for title fallback. The optional Patch export also records the associated `full_symptom`. |
| `component.csv` | Share of all records carrying each GCC component or explicit LLVM component label. LLVM labels may overlap. Records without component labels appear separately. |
| `component_family.csv` | LLVM label prefixes before the first colon, counted once per family per record. |
| `channel.csv` | Revised Full fuzzing markers from `results/discussion/fuzzer_user_classification_full.json`, transferred by report ID. Unmarked reports may have unknown origins. |
| `priority.csv` | GCC P1 through P5 among valid priorities. The P1+P2 row combines two existing groups. Missing priorities have counts only. |
| `lifecycle.csv` | Valid sample sizes and median days from `results/rq1/time_intervals_full_*.csv`. Each Patch record inherits its report's intervals and resolution source. Differences use unrounded medians. |

T2–T4 uses every valid resolution interval. Both engagement phases use
the same records with T2 ≤ T3 ≤ T4, as in the RQ1 table. GCC T1–T2 uses
valid nonnegative reporting delays. LLVM T1 depends on running available
regression tests on release binaries, so we omit that comparison.
`NA` marks an undefined or inapplicable value.
