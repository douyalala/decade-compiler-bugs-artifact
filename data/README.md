# Data

The data are distributed as JSON shards. Every shard contains one JSON array
of bug records.

## Layout and record counts

| Directory | Records | Description |
|---|---:|---|
| `dataset_full/gcc` | 23,509 | GCC tracker reports and discussion metadata |
| `dataset_full/llvm` | 15,447 | LLVM tracker reports and discussion metadata |
| `dataset_patch/gcc` | 12,858 | GCC bugs linked to fix and regression-test patches |
| `dataset_patch/llvm` | 8,420 | LLVM bugs linked to fix and regression-test patches |

## Ground truth and model records

| Path | Contents |
|---|---|
| `human-annotations/gcc.jsonl`, `human-annotations/llvm.jsonl` | Author labels for the 240-report validation sample: `id`, `channel` (four-way), `symptom` (six-way). Nothing else is recorded; the review protocol is documented in the manuscript. |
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
| `fix_at`, `last_fix_at` | Fix timestamps used by lifecycle analyses |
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
