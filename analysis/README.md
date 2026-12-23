# Analysis

Run scripts from the repository root. Shared code is in `common/`; analysis
outputs are written to the matching directory under `results/`.

## RQ1

| Script | Output |
|---|---|
| `rq1/analyze_symptoms_full.py` | Symptom distributions and donut charts |
| `rq1/analyze_yearly_trends.py` | Annual symptom trends |
| `rq1/analyze_correctness_scope.py` | Correctness-scope breakdown |
| `rq1/compute_lifecycle_full.py` | T1–T4 per-report intervals and coverage using Git committer time |
| `rq1/compare_sun_2016.py` | Lifecycle comparison with Sun et al., including `table4.csv`, creation-year counts, and symptom subgroups from `study_tables.py` |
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
  report-to-commit durations (C1). Both stages use the same reports with T2 ≤ T3 ≤ T4 (C2). Blank estimates indicate
  empty samples. The figures directory contains PDF and PNG versions.

## RQ3

| Script | Output |
|---|---|
| `rq3/extract_test_features.py` | Structured test fingerprints and coverage |
| `rq3/compute_lift.py` | Option, language, and oracle lift tables |
| `rq3/adjust_lift.py` | Exact enrichment tests and Benjamini–Yekutieli adjustment across all eligible pairs |
| `rq3/audit_vocabulary.py` | Checks on the published features and vocabulary, with language tokens grouped by extraction rule |
| `rq3/component_inputs.py` | Test-file formats and language vocabularies by tracker component |

### Reproduce the vocabulary and file-type analysis

From the repository root, run the following commands with Python 3.10 or later.
They read the published features, Dataset-Patch records and lift results. Both
scripts also run after the lift tests in `run_all.py`.

    python analysis/rq3/audit_vocabulary.py --root . --out results/rq3/token_audit
    python analysis/rq3/component_inputs.py --root . --out results/rq3/token_audit

**Token sources.** Both compilers use diff headers to identify test files.
Before computing coverage or lift, `extract_test_features.py` discards
`SUITE_` markers that encode where developers placed tests. For LLVM, the
extractor uses the extensions `.ll`, `.mlir`, `.td`, `.s` or `.asm`, and `.bc`
to identify file formats. A patch containing a `.mlir` file enables dialect
matching across the added test lines in that patch. For example,
`DIALECT_linalg` requires a matching expression in the text. The directory
name alone cannot produce this token.

**Vocabulary.** The GCC extractor maps selected source constructs to fixed
categories. For example, different `__builtin_*` names share `LANG_builtin`.
LLVM reuses these rules and also distinguishes IR opcodes, attributes, types,
calling conventions, metadata, MLIR dialects and normalized `@llvm.*` names.
The `LANG_llvm_intr_` family includes intrinsics and other reserved symbols
such as `@llvm.global_ctors`. The extractor retains up to three name segments
and strips recognized type suffixes. The audit counts each distinct token once.
Names that can be produced by both a shared rule and an LLVM-specific text
rule, such as `LANG_openmp`, count in the shared family.

**Test files.** Each Dataset-Patch row counts once per file type if at least
one matching test file has a nonempty added line. The source group uses
`.c`, `.cc`, `.cp`, `.cpp`, `.cppm`, `.cxx`, `.c++`, `.f`, `.for`, `.ftn`,
`.f77`, `.f90`, `.f95`, `.f03`, `.f08` and `.f18`, ignoring case. The LLVM IR
and MLIR groups use `.ll` and `.mlir`, respectively. Percentages use all
Dataset-Patch rows for that compiler. Groups can overlap. File-format tokens
check headers at patch level, so their frequencies can differ from counts
of files with added lines.

**Components.** As in the lift analysis, we keep the last metadata and feature
row per report ID and use every explicit component assignment. Within each
component we take the union of all observed language tokens, including rare
ones. Different components can share tokens. A separate column excludes
`LANG_llvm_intr_` names to show their contribution to vocabulary size. This
comparison leaves the coverage and lift inputs unchanged.

The [audit tables](../results/rq3/token_audit/) contain the following records.

| File | Contents |
|---|---|
| `coverage_checks.csv` and `feature_checks.csv` | Coverage and vocabulary checks, plus directory, extension and dialect markers per feature row |
| `language_families.csv` and `language_tokens.csv` | Distinct names per family and the family and row frequency of each language token |
| `test_formats.csv` and `input_rows.csv` | File types and suffixes per compiler and per patch, component labels, and the last-row indicator for each report ID |
| `component_vocabularies.csv` and `component_tokens.csv` | Counts and distinct names per component, with a flag for components meeting the lift target threshold |

### Reproduce the lift tests

From the repository root, run the following commands with Python 3.10 or later.
The tests use the standard library. The analysis reads the existing test features
and Dataset-Patch shards. It also runs after `compute_lift.py` in `run_all.py`.

    python analysis/rq3/test_lift_exact.py
    python analysis/rq3/adjust_lift.py

The [results](../results/rq3/lift_significance/) cover compiler options and
language features paired with components, and test oracles paired with symptoms.
As in the original lift analysis, we retain the last record and feature row for
each `instance_id` in shard and input order. A component observation is a
report–component assignment. Reports without component labels contribute no
component observations. Each report contributes one symptom observation,
including `Uncategorized`. Reports with no tokens in the dimension still
contribute to its denominator.

For each pair, `N` counts observations, `X` counts observations with the token,
`Y` counts observations with the target, and `C` counts co-occurrences.
Lift is `C * N / (X * Y)`. For the one-sided enrichment test, each element
of `strata` gives `[k, n, x, y, c]`. Within the stratum of reports with `k`
components, `n` counts reports, `x` and `y` count reports with the token and
the target respectively, and `c` counts reports with both. The component
analysis counts a report with `k` labels in `k` assignments but at most once
for any specific target. Symptom tests use a single stratum with `k = 1`.

We use Fisher's exact test for GCC components and for symptoms in both
compilers. For LLVM components we stratify by the number of distinct component
labels on each report before filtering targets. Under the null, token sets are
exchangeable among reports within each stratum. We keep each report's entire
label set intact and convolve the stratum-specific hypergeometric distributions
to obtain the probability of at least the observed total overlap.

All pairs with `X >= 20` and `Y >= 20` form one family across both compilers
and all three dimensions. We apply the Benjamini–Yekutieli (BY) procedure to
this family, including pairs with zero overlap. The ranking threshold
`C >= 5` is applied only for presentation. The test uses integer counts and
60-digit decimal arithmetic for the final probabilities and adjustment.

| File | Contents |
|---|---|
| [lift_pairs.csv](../results/rq3/lift_significance/lift_pairs.csv) | Every eligible pair, counts, strata, lift, raw one-sided `p`, adjusted `p_by`, and indicators for `display` (C ≥ 5), `positive` (lift > 1) and `pass_by` (p_by ≤ 0.05). |
| [lift_maxima.csv](../results/rq3/lift_significance/lift_maxima.csv) | The maximum lift among pairs meeting the ranking threshold in each compiler and dimension. `paper_max` derives directly from the integer counts and `paper_p_by` gives the adjusted value to three significant digits. |
| [lift_summary.csv](../results/rq3/lift_significance/lift_summary.csv) | Per-group counts of tests, displayed pairs, displayed positive pairs and their BY rejections. `all_pass` includes rejections below the ranking threshold. All decisions use the same global adjustment. |
| [lift_examples.csv](../results/rq3/lift_significance/lift_examples.csv) | Pairs for the worked example, the reported associations and additional pass checks, matched by name using [lift_examples.json](rq3/lift_examples.json). |

All six maximum-lift pairs and all but one of the association examples in
Section 5.2 (`role=association`) pass the BY adjustment at a false discovery
rate of 0.05. The exception is GCC `DIR_expect_note` with Diagnostic. The worked example in Section 5.1 (`role=illustration`) shows
how to form pairs. The file also includes the other named-pass checks
(`role=other_pass`), including those that did not pass the adjustment.

The original lift CSV files retain their three-decimal values. Computing the
two-decimal display directly from counts avoids double rounding. For example,
the GCC language maximum for `LANG_fortran_character` and `libfortran` is
`27 * 11381 / (406 * 52)`, which rounds to 14.56.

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

Run the [GCC field history, T1 selection and T3 comparisons](discussion/README.md#lifecycle-timestamps)
offline with the supplied intervals and revised discovery labels.

```bash
python3 analysis/discussion/compare_lifecycle.py
python3 analysis/discussion/compare_t1_selection.py
python3 analysis/discussion/validate_lifecycle.py
```


The [Git endpoint and change point checks](discussion/README.md#git-endpoint-and-change-point-checks)
use the stored intervals and assignment events. To regenerate the shuffled
orders, use the optional simulation command there. The lifetime strata in
RQ4 use the training median of valid T2–T4 intervals for each compiler.
Queries with missing or negative intervals retain their rankings and have
a null stratum. Only the short and long groups exclude those queries.
