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
