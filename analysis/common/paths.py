"""Repository paths shared by the analysis scripts."""

import os
from pathlib import Path


ANALYSIS_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = Path(os.environ.get("DECADE_BUGS_ROOT", ANALYSIS_ROOT.parent)).resolve()
DATA_ROOT = PROJECT_ROOT / "data"
RESULTS_ROOT = PROJECT_ROOT / "results"
GCC_FULL_DIR = DATA_ROOT / "dataset_full" / "gcc"
LLVM_FULL_DIR = DATA_ROOT / "dataset_full" / "llvm"
GCC_PATCH_DIR = DATA_ROOT / "dataset_patch" / "gcc"
LLVM_PATCH_DIR = DATA_ROOT / "dataset_patch" / "llvm"


def result_dir(rq: str) -> Path:
    path = RESULTS_ROOT / rq
    path.mkdir(parents=True, exist_ok=True)
    return path
