#!/usr/bin/env python3
"""Run all analyses in dependency order."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
ANALYSIS = ROOT / "analysis"


def run(relative: str, *args: str) -> None:
    command = [sys.executable, str(ANALYSIS / relative), *args]
    print("+", " ".join(command), flush=True)
    environment = os.environ.copy()
    environment["DECADE_BUGS_ROOT"] = str(ROOT)
    environment.setdefault(
        "MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "decade-bugs-matplotlib")
    )
    subprocess.run(command, cwd=ROOT, env=environment, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-rq4", action="store_true", help="Skip the slower BM25 experiments")
    parser.add_argument("--threads", type=int, default=8)
    args = parser.parse_args()

    # RQ2 classification is an input to lifecycle slices and RQ4.
    run("rq2/classify_fuzzer_user.py")

    run("rq1/analyze_symptoms_full.py")
    run("rq1/analyze_yearly_trends.py")
    run("rq1/analyze_correctness_scope.py")
    run("rq1/compute_lifecycle_full.py")
    run("rq1/compare_sun_2016.py")
    run("rq1/analyze_metadata_component_hotspots.py")
    run("rq1/fix_function_count.py")

    run("rq2/analyze_symptom_priority_fuzzer_user.py")
    run("rq2/analyze_fuzzer_user_lifecycle.py")
    run("rq2/analyze_fuzzer_user_component.py")

    run("rq3/extract_test_features.py")
    run("rq3/compute_lift.py")

    if not args.skip_rq4:
        run("rq4/run_bm25s_fl.py", "--n-threads", str(args.threads))
        run("rq4/generate_bm25s_tables.py")
        run("rq4/analyze_lifecycle_localization.py", "--n-threads", str(args.threads))


if __name__ == "__main__":
    main()
