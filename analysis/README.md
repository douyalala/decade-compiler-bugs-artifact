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

The classifier checks the reporter and report text and also matches tracker IDs
against attributed discoveries in published papers and official tool lists.
`common/discovery_sources.json` records each attribution, source URL and table or
list location, including verified GitHub-to-Bugzilla aliases. Unmarked reports
can have unknown origins. Dataset-Patch inherits the Full label by tracker ID.

## Discussion

| Script | Output |
|---|---|
| `discussion/build_revised_labels.py` | Revised fuzzer/non-fuzzer labels from attributed discoveries |
| `discussion/evaluate_human_labels.py` | Classifier accuracy and recall against the author labels |
| `discussion/evaluate_symptom_labels.py` | Symptom confusion matrix against the author labels |
| `discussion/summarise_channels.py` | Fuzzer share on Dataset-Full and Dataset-Patch |
| `discussion/ablation_reporter.py` | Reporter ablation and classified-symptom comparisons |
| `discussion/coverage_counts.py` | Component and symptom label coverage |

These scripts score the classifier against `data/human-annotations` and write to
`results/discussion`, leaving the published `results/rq2` numbers untouched. See
[discussion/README.md](discussion/README.md) for the run order.

### Dataset-Patch representativeness

Run `python3 analysis/discussion/compare_datasets.py` to reproduce the
[Full/Patch comparisons](../results/discussion/representativeness/) for
symptoms, components, discovery channel, priority, and lifecycle. The
[analysis notes](discussion/README.md#dataset-patch-representativeness)
explain how the percentages are calculated.

### Section 4.1 trends by symptom and discovery channel

From the artifact root, use the supplied RQ1 intervals and revised discussion
labels. If rebuilding inputs, first follow the RQ1 and discussion instructions.

```bash
uv run python analysis/rq2/analyze_symptom_channel_trends.py
uv run python analysis/rq2/plot_symptom_channel_trends.py
```

The scripts write to [symptom_channel_trends](../results/rq2/symptom_channel_trends/).
Both annual and five-year tables group Dataset-Full reports by creation year
(2016–2025). Five-year estimates pool individual reports. The scripts use
the RQ1 symptom rules and the revised Full labels in results/discussion,
joining on compiler and report ID. The interval files supply durations only.

- counts.csv gives the fuzzer-found fraction within each symptom (figure A2)
  and the corresponding counts (A1).
- symptom_shares.csv gives each symptom's share within a channel, using all
  or only classified reports (A3).
- priority.csv uses GCC P1–P5 reports. The high-priority share combines P1 and P2 (B).
- lifecycle.csv reports the median and valid count of finite, nonnegative
  durations for each phase separately (C1 and C2). Blank estimates indicate
  empty samples. The figures directory contains PDF and PNG versions.

## RQ3

| Script | Output |
|---|---|
| `rq3/extract_test_features.py` | Structured test fingerprints and coverage |
| `rq3/compute_lift.py` | Option, language, and oracle lift tables |

## RQ4

| Script | Output |
|---|---|
| `rq4/localize.py` | Validation grids, selected parameters, UTC splits, file dictionaries and complete rankings by method and time window |
| `rq4/summarize_localization.py` | Per-report outcomes, Top-1/5/10, MAP, popularity and oracle references, paired McNemar and bootstrap results, and LaTeX tables |
| `rq4/checks_section6.py` | Structured-report token coverage by lifetime stratum and paired sign tests between retrieval configurations |

Use `uv run --extra localization python analysis/rq4/localize.py` for retrieval, or `uv run python analysis/rq4/summarize_localization.py` to rebuild statistics from the distributed rankings. RQ1 supplies the lifecycle durations and the curated Dataset-Patch report labels in `data/localization_discovery_labels.json` supply the discovery groups. BGE downloads the pinned model on first use and caches document and query embeddings locally. The reported encoding used FP16 on an RTX 5090; CPU encoding uses FP32. The ranking entry point uses one BLAS thread per process to reproduce the ordering of near-tied dense scores. Use fewer validation workers on memory-constrained machines.

In each split, `files.json` maps file indices to paths. Each `ranking` matrix in an NPZ file has one row per test query in `split.json`, in the same order. Nonnegative entries index the file dictionary; trailing -1 entries mark unused positions. `popularity.json` is the shared query-independent ranking. The input manifests identify source shard and array offset for each eligible row. The 2024 results are the main evaluation. The lifecycle directory uses the 2023 winners with the extended 2024–2025 test window.

For example, run one script with:

```bash
uv run python analysis/rq1/analyze_symptoms_full.py
```

Use `run_all.py` to satisfy cross-analysis dependencies automatically.

### Audit of file names in RQ4 queries

Run `uv run python analysis/rq4/audit_query_clues.py` from the artifact root. The audit reads the main split and saved rankings in `results/rq4/2024/`. It compares each cleaned test query with the eligible files modified by its fix. This comparison takes place after retrieval. Each input row is counted once per method, including rows with repeated report IDs.

The following files are in [results/rq4/query_audit/](../results/rq4/query_audit/).

- `queries.jsonl` lists matched files and the first correct file rank within the top five (`null` for a miss). Group A has a full target path or a directory suffix that identifies the file uniquely among eligible project paths. Group B has a complete target file name but no group A match. Group C has neither match. Matching is case sensitive and recognizes observed GCC `.c` to `.cc` renames. We flag ambiguous names and exclude a match if its directory suffix identifies a different file. Names without an extension require a directory or header notation. Function names and stack traces remain in the query.
- `summary.csv` reports group sizes, shares and Top-5 hits for Base and Full. The columns `gain` and `loss` count queries hit only by Full and only by Base, respectively. The difference in percentage points is `pp = 100 × (gain − loss) / n`.
- `cases.jsonl` pairs each cleaned query with its actual fix files and the historical reports that contributed positive votes to those files among the ten highest-ranked Full neighbors. The field `target_filename_present` refers only to the test query. Each voter includes its rank, cleaned text and the files it supported.
- `full_neighbors.json` stores the ordered, positive-scoring neighbor row indices for each sampled query, keyed by compiler, method and query row. To reconstruct the indices from the vector cache created by `localize.py`, run `uv run python analysis/rq4/audit_query_clues.py --vectors .cache/rq4 --output .cache/query_audit`.

For each compiler and retrieval method, we select two queries where Full hits a fix file in the top five and Base misses. We prioritize the highest-ranked hits, breaking ties by shuffling with seed `20261218` before a stable sort. The first query names a correctly ranked file by path or unambiguous file name. The second belongs to group C. We skip previously selected report IDs within each compiler. Selection proceeds through GCC and LLVM, each in BM25, BGE and Hybrid order.

## LLVM T1

`data/llvm_t1/` contains qualified bug-by-release outcomes, regression-version fields, and release dates. The lifecycle analysis joins these fields by instance ID. LLVM versions use exact date matching; GCC retains its existing normalization. T1 intervals are computed only when their timestamps are chronologically valid.

### Lifecycle timestamps

Run the [GCC field history and T3 comparisons](discussion/README.md#lifecycle-timestamps)
offline with the supplied intervals and revised discovery labels.

```bash
python3 analysis/discussion/compare_lifecycle.py
```
