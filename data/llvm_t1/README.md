# LLVM T1 data

This directory contains the results of testing LLVM regression cases against
released compiler binaries. The analysis uses the release date of the earliest
version in `known_to_fail` as an estimate of T1. It does not require an earlier
passing version. The estimate can differ from the date of the introducing
commit. Some failures were first confirmed after a bug was reported, so the
T1–T2 analysis checks the ordering of the two timestamps.

## Files

- `llvm_bug_version_results.csv` has one row per LLVM Dataset-Patch instance
  and one column per version label. Each cell combines all tests for that
  instance and version.
- `llvm_regression.json` contains an array of objects with the fields `repo`,
  `instance_id`, and `regression`. The regression object follows the GCC schema.
  The fields `known_to_work` and `known_to_fail` contain lists of version
  strings or `null` when empty. The field `context_search` is always `null`.
- `llvm_version_release_dates.json` contains release dates in ISO format.
- `provenance.json` records the inclusion criteria, counts, file hashes, sizes,
  and validation results.

## Test outcomes and releases

A cell is `fail` if any qualifying test failed. Otherwise, it is `pass` if
at least one qualifying test passed. All other cells are `unsupported`.
This includes tests that could not be adapted, execution errors, insufficient
evidence, missing results, and excluded versions. Some cells have no test run.
Only qualifying outcomes contribute to the failure counts.

The matrix covers all LLVM Dataset-Patch instances, including those with
only `unsupported` outcomes, across 125 version labels. The binary labeled
18.1.0 was a release candidate. Its column remains in the CSV with all cells
marked `unsupported`. The release date mapping covers 124 releases and
excludes that label, as do the known version lists. Dataset-Full instances
without a test patch have no corresponding test results.

## Using the data

[The lifecycle analysis](../../analysis/rq1/compute_lifecycle_full.py) matches
`llvm_regression.json` entries by `instance_id` and uses the LLVM release
dates in [the interval analysis module](../../analysis/common/time_interval_analysis.py).
