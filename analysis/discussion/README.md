# Discussion: human labels and the revised channel classification

`data/human-annotations` is the ground truth for the Discussion section: 200
reports (100 GCC, 100 LLVM) that the author read and labelled by hand. Each row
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
rebuilt from `analysis/common/discovery_sources.json`
and the reporter and text markers in `results/rq2`. The original predictions
used for stratified sampling are stored in `results/discussion/marker_only.json`.
The validation sample contains 50 reports per original prediction stratum
for each compiler.

The two authors' labels before discussion are in the top-level files of
`data/human-annotations` and its `second-author` subdirectory, respectively.
After discussion, the authors retained the top-level labels for classifier
evaluation. Agreement is the fraction of exact matches for each task across
all reports, including `outside`, `likely-fuzzer` and `unknown`.

## Pipeline

Run from the repository root, in this order:

```bash
python3 analysis/discussion/build_revised_labels.py      # revised labels
python3 analysis/discussion/evaluate_human_labels.py     # accuracy / recall / counts
python3 analysis/discussion/annotation_agreement.py     # agreement before discussion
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

Everything lands in `results/discussion`; `results/rq2` keeps the corresponding three-signal
numbers. The three RQ2 scripts take the subdirectory through
`DECADE_BUGS_RESULT_SUBDIR`. The marker-only predictions and three-signal
predictions are compared in `human-label-metrics.json`.

## Outputs

| File | Contents |
|---|---|
| `fuzzer_user_classification_full.json` | Revised per-issue labels, same schema as `results/rq2` |
| `retained.csv` | Retained author annotations by compiler and original prediction |
| `marker-audit.json` | Author labels by reporter and keyword matches |
| `marker_only.json` | Reporter and text predictions before matching attributed reports |
| `annotation-agreement.json` | Exact label agreement before discussion for each task |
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
- `analysis/rq2/classify_fuzzer_user.py` writes the three-signal predictions
  to `results/rq2`. `summarise_channels.py` produces the summary table
  without touching the labels.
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

T2–T4 uses every valid resolution interval. Both stages of the discussion use
the same records with T2 ≤ T3 ≤ T4, as in the RQ1 table. GCC T1–T2 uses
valid nonnegative estimates of regression latency. LLVM T1 depends on running available
regression tests on release binaries, so we omit that comparison.
`NA` marks an undefined or inapplicable value.

## Lifecycle timestamps

From the artifact root, run the following commands in the project environment.
Use --output-dir to write a separate copy of the results. The analysis reads
the supplied RQ1 interval files, Dataset-Full and the revised Full discovery
labels. It needs no network access or new change point detection.

```bash
python3 analysis/discussion/compare_lifecycle.py
python3 analysis/discussion/compare_t1_selection.py
```

### GCC T1 selection

The second command compares reports with a mapped failing release date (T1)
on or before report creation (T2) with reports whose mapped date falls later.
Only the first group contributes to the regression latency estimates in Table 4.
Both groups have version information. Reports without a mapped T1 enter neither group.

The [selection table](../../results/discussion/lifecycle/gcc_t1_selection.csv)
counts each report once by the mapping that determines its earliest date.
For ties, the order is exact match, removal of a trailing patch-level zero,
development version `x.0` mapped to release `x.1`, then other fallbacks to `x.1`.
The last two rules may assign a release date after a report filed during development.
The script checks each date against the supplied RQ1 intervals.

Mapping, Crash and Fuzzer-found percentages use all reports in the group,
including unclassified reports. Symptoms follow RQ1 and discovery labels come
from the revised Full classification. Median T2–T4 uses finite nonnegative
intervals. For the per-report version matches, dates, labels and durations,
run the second command with `--records --output-dir path/to/output` to generate
`gcc_t1_reports.jsonl` alongside the table.

### GCC annotation history

The [field histories](../../data/lifecycle/gcc_known_to_fail.jsonl) cover the
reports with T1 no later than T2 in the snapshot. The analysis reverses
Bugzilla additions and removals from that snapshot, then replays them in
order through 2025-12-31. Earlier Bugzilla edits sometimes replace a whole
space-separated list. When old and new values overlap, both must match
the complete states on their respective sides. The output identifies
conflicts with the snapshot, composite snapshot tokens that would require
retokenizing the original input, and reports with changes only after the
study window. These reports stay in the original lifecycle results.

The recording lag is the number of UTC calendar days from report creation
to the first nonempty entry. A zero denotes the same day. Both the first
entry and the snapshot use the original GCC release mapping. The paired
comparison requires T1 no later than T2 in both states. For each statistic,
the reduction is calculated as 100 × (snapshot − first entry) / snapshot
before rounding. A positive change_days in the report file means the snapshot
interval is longer.

### T3 comparison groups

A contains reports with a detected T3 and valid T2–T3, T3–T4 and T2–T4
intervals. B contains reports without a detected T3. C contains the remaining
reports with a detected T3. The detection comparison uses A plus C versus B.
The decomposition comparison uses A versus B plus C.

Both comparisons use the Full symptom, component and discovery rules from
the dataset comparison. Component shares include unlabeled reports in their
denominators and count a report once per component. P1/P2 uses GCC reports
with priorities P1 through P5. T2–T4 medians use finite nonnegative durations.
Differences are left group minus right group before rounding. Share differences
are in percentage points and median differences are in days.

### Output files

The [lifecycle directory](../../results/discussion/lifecycle/) contains
history_summary.json (recording lags, coverage and paired changes), paired.csv
(one row per GCC report with a valid T1–T2), gcc_t1_selection.csv (mapped
GCC reports grouped by T1–T2 validity), t3_membership.csv (group for
every Full report), t3_profiles.csv (counts, denominators and summaries) and
t3_comparison.csv (differences between groups).


### Git endpoint and change point checks

From the artifact root, the first command reads the supplied permutation
archives and the second regenerates them from Dataset-Full. Both use the
same RQ1 interval files and [event inputs](../../data/README.md#git-timestamps-and-assignment-histories).

```bash
python3 analysis/discussion/validate_lifecycle.py
python3 analysis/discussion/validate_lifecycle.py --simulate --workers 4 --output-dir results/rebuilt
```

RQ1 uses the report creation date at midnight UTC for T2. The unique
linked Git object's committer timestamp is T4. The columns
`t4_status` and `valid_decomposition` identify a nonnegative total duration
and a complete two-stage observation, respectively. Both stage durations
are empty unless T2 ≤ T3 ≤ T4. The legacy flag `has_valid_T3` records detection
alone. Use `compare_lifecycle.py --t3-only` to refresh the T3 profiles without
replaying T1 histories.

The detector sorts all parseable `Time` entries in `comment_details`, retaining
ties and automated entries. It requires at least five timestamps. It applies
PELT to successive gaps in hours with L2 cost, minimum segment length 2,
a candidate grid spacing of 5 and penalty log(number of gaps). At the first
internal cut where the mean of up to three following gaps is lower than
the positive mean of up to three preceding gaps, it records the timestamp
ending the first gap after the cut. The full thread can include later
comments. Only the timestamp of the selected acceleration is tested against T4.

Each eligible report with valid T2–T4 enters 999 trials, including reports
without an observed T3. Each trial shuffles gaps separately on either side
of T4. The first and last timestamps, ties at the first timestamp and T4,
and the gap straddling T4 are fixed. A sequence with no movable gaps retains
its original detection result. The Python random seed string joins 20261223,
the lowercase compiler and the report ID with vertical bars. Archives in
`shuffles/` store the report IDs, times and one T3 per report and round in
UTC seconds. A value of -1 records no detection.

The assignment check uses the earliest identifiable assignment to a person
in the tracker histories. Queues, bots, unassignments and placeholders
are excluded. An ambiguous earlier assignment or an uncertain initial
assignee prevents substitution of a later reassignment. For migrated LLVM
reports the two histories are reconciled in UTC. Only assignments between
T2 and T4 inclusive enter the comparison.

The following outputs are in [results/discussion/lifecycle](../../results/discussion/lifecycle/).

| File | Interpretation |
|---|---|
| `t3_stages.csv` | Pre- and post-boundary medians in days, with their difference. The observed and shuffled rows use each order's valid splits. The paired rows use identical reports with the two different boundaries. |
| `t3_assignment.csv` | Coverage among reports with a valid T3, median signed T3 minus assignment, and median absolute distance in days. |
| `t3_matched.csv` | Medians across rounds of the matched count and both within-round absolute distance medians. Reports must have a valid assignment and both valid splits in the same round. |
| `*_pairs.csv` | Assignment evidence, pair status and differences for each valid T3. |
| `*_rounds.csv` | Stage medians, their difference and the matched comparison for every round. Each summary column takes its own median across rounds. |
