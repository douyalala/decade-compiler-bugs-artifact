# Data

The data are distributed as JSON shards. Every shard contains one JSON array
of bug records.

We collected reports in January 2026. The study includes fixed reports created
between January 1, 2016 and December 31, 2025. Dataset-Full supplies the creation date for both layers. Each Patch
timestamp is the corresponding Full date at midnight UTC. See [collection metadata](collection.json) and [annual counts](../results/rq1/annual.csv).

[Reported values](reported_values.json) records the original collection
counts, cited historical comparisons and the fixed change-point method
comparison separately from the creation-year cohort results.

## Layout and record counts

| Directory | Records | Description |
|---|---:|---|
| `dataset_full/gcc` | 20,174 | GCC tracker reports and discussion metadata |
| `dataset_full/llvm` | 14,443 | LLVM tracker reports and discussion metadata |
| `dataset_patch/gcc` | 11,381 | GCC bugs linked to fix and regression-test patches |
| `dataset_patch/llvm` | 8,345 | LLVM bugs linked to fix and regression-test patches |

## Ground truth and model records

| Path | Contents |
|---|---|
| `human-annotations/gcc.jsonl`, `human-annotations/llvm.jsonl` | Author labels for the 200-report validation sample: `id`, `channel` (four-way), `symptom` (six-way). Nothing else is recorded; the review protocol is documented in the manuscript. |
| `human-annotations/second-author/gcc.jsonl`, `human-annotations/second-author/llvm.jsonl` | Second author’s labels for the same reports before discussion, used to compute agreement. |
| `models/bge-large-en.json` | Encoder identity and configuration (max positions, hidden size, layers) used by the RQ2 classifier and RQ4 file localization. |

## Common fields

| Field | Meaning |
|---|---|
| `instance_id` | Dataset record identifier |
| `created_at` | Report creation date or Unix timestamp |
| `fix_commit` | Fix commit hash, when available |
| `repo` | Compiler repository identifier |
| `product` | Tracker product or project |
| `component` | GCC tracker component |
| `label` | LLVM tracker labels |
| `keywords` | GCC tracker keywords |
| `priority` | GCC tracker priority |
| `duplicate` | Duplicate-report metadata |

## Dataset-Full fields

Dataset-Full contains tracker-level records used for symptom, lifecycle,
component, and discovery-channel analyses.

| Field | Meaning |
|---|---|
| `summary` | Report title |
| `comment_details` | Ordered comments with `ID`, `Commenter`, `Time`, and `Text` |
| `fix_commit_candidates` | Candidate fix commits associated with the report |
| `commit_contexts` | Commit-linking context |
| `status`, `resolution`, `version` | Tracker metadata |
| `known_to_fail`, `known_to_work` | GCC regression-version metadata |

Additional tracker-specific fields retain their source names, including LLVM
fields prefixed with `bz_`.

## Dataset-Patch fields

Dataset-Patch contains records with both a fix patch and a committed regression
test.

| Field | Meaning |
|---|---|
| `problem_statement` | Initial report text available before the fix |
| `problem_statement_source` | Provenance of the initial report text, when present |
| `fix_patch` | Unified diff of the fix |
| `test_patch` | Unified diff containing the regression test |
| `buggy_commit` | Bug-inducing or pre-fix commit metadata |
| `fix_at`, `last_fix_at` | Source timestamps retained with the patch record |
| `regression` | Regression-version metadata |
| `fail2pass` | Paths of committed regression-test files. This list records file names only and contains no pre-fix or post-fix execution outcomes. |

For LLVM, `problem_statement` is the issue title followed by the initial issue
body, and `problem_statement_source` is
`tracker_title_and_initial_body`. GCC `problem_statement` is stored directly in
the distributed Dataset-Patch records.

Credential-shaped strings embedded in upstream public tracker build logs are
redacted in this public release. These redactions do not affect any field or
text marker used by the analyses.

## LLVM T1

`data/llvm_t1/` contains qualified bug-by-release outcomes, regression-version fields, and release dates. The lifecycle analysis joins these fields by instance ID. LLVM versions use exact date matching; GCC retains its existing normalization. T1 intervals are computed only when their timestamps are chronologically valid.

For localization subgroup evaluation, `localization_discovery_labels.json` stores the curated discovery classification keyed by compiler and report ID (true for fuzzer-found). It is joined only after retrieval and ranking.

## GCC version history

[lifecycle/gcc_known_to_fail.jsonl](lifecycle/gcc_known_to_fail.jsonl) contains
one record per GCC report with a valid T1–T2 interval. Each record contains
the numeric Bugzilla report ID and its cf_known_to_fail changes in timestamp
order. The changes contain only the UTC timestamp (when) and version strings
(removed and added). The source is the public [GCC Bugzilla API](https://gcc.gnu.org/bugzilla/),
queried via Bug.history on 2026-12-18. The analysis uses changes through
2025-12-31. The file retains later changes so the date restriction can be audited.

## Git timestamps and assignment histories

[git_commits.csv](lifecycle/git_commits.csv) is the lookup for the
`fix_commit` identifier already selected for each Dataset-Full report. Keys
are compiler and identifier. Each successful lookup records a full Git object
ID and UTC committer time in Unix seconds. We used local objects from
`gcc-mirror/gcc` and `llvm/llvm-project` and checked missing objects in the
corresponding GitHub repository. For an ambiguous short identifier, we kept
a result only if exactly one matching object was a commit. The lookup status
distinguishes missing objects, non-commits and unresolved ambiguity. A
resolved object can still predate the report. The interval file flags those
reports separately.

[The GCC histories](lifecycle/gcc_assignments.json.gz) and
[LLVM histories](lifecycle/llvm_assignments.json.gz) preserve the times and
account categories of assignment events. Each compressed JSON array contains
one record per Full ID. Bugzilla records use the old and new `assigned_to`
categories. GitHub records contain assigned events. For migrated LLVM reports
we recovered the old tracker identifier from `bz_id` or a unique Bugzilla
link in the migration header, then checked the original creation date.
The archived final account category helps identify missing initial
assignments. The event files omit developer identities.
