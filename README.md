# A Decade of Compiler Bugs: An Empirical Study of GCC and LLVM

This repository provides analysis-ready GCC and LLVM bug datasets, the
analysis code, and the generated results.

## Repository layout

- `data/`: Dataset-Full and Dataset-Patch; see `data/README.md`
- `analysis/`: RQ1–RQ4 analysis scripts; see `analysis/README.md`
- `results/`: generated tables, figures, and machine-readable summaries
- `run_all.py`: runs the analyses in dependency order

## Dataset size

| Layer | GCC | LLVM |
|---|---:|---:|
| Dataset-Full | 23,509 | 15,447 |
| Dataset-Patch | 12,858 | 8,420 |

LLVM Dataset-Patch contains 8,420 records and 8,377 unique `instance_id`
values. Records are retained as distributed because an issue can be linked to
multiple fix commits.

## Environment

Python 3.10–3.13 and [uv](https://docs.astral.sh/uv/) are required.

```bash
uv sync --frozen
```

## Reproduce

Run RQ1–RQ3:

```bash
uv run python run_all.py --skip-rq4
```

Run all analyses, including BM25, dense BGE, and hybrid file localization:

```bash
uv run --extra localization python run_all.py --threads 8
```

Outputs are written to `results/rq1` through `results/rq4`. Individual
scripts can also be run from the repository root as documented in
`analysis/README.md`.

To recompute all localization tables and paired statistics from the published file rankings (no encoder or GPU required):

```bash
uv run python analysis/rq4/summarize_localization.py
```
