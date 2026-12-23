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


def run(relative: str, *args: str, result_subdir: str = "rq2") -> None:
    command = [sys.executable, str(ANALYSIS / relative), *args]
    print("+", " ".join(command), flush=True)
    environment = os.environ.copy()
    environment["DECADE_BUGS_RESULT_SUBDIR"] = result_subdir
    environment["DECADE_BUGS_ROOT"] = str(ROOT)
    environment.setdefault(
        "MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "decade-bugs-matplotlib")
    )
    subprocess.run(command, cwd=ROOT, env=environment, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-rq4", action="store_true", help="Skip the file-localization experiments")
    parser.add_argument("--threads", type=int, default=8)
    args = parser.parse_args()

    # RQ2 classification supplies the discovery-channel analyses.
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

    run("discussion/build_revised_labels.py")
    run("discussion/evaluate_human_labels.py")
    run("discussion/evaluate_symptom_labels.py")
    run("discussion/annotation_agreement.py")
    run("discussion/summarise_channels.py")
    run("discussion/coverage_counts.py")
    for script in ("analyze_symptom_priority_fuzzer_user", "analyze_fuzzer_user_lifecycle",
                   "analyze_fuzzer_user_component"):
        run(f"rq2/{script}.py", result_subdir="discussion")
    run("discussion/ablation_reporter.py")
    run("discussion/compare_datasets.py")
    run("discussion/compare_lifecycle.py")
    run("discussion/validate_lifecycle.py")
    run("discussion/compare_t1_selection.py")
    run("rq2/analyze_symptom_channel_trends.py")
    run("rq2/plot_symptom_channel_trends.py")

    run("rq3/extract_test_features.py")
    run("rq3/compute_lift.py")
    run("rq3/adjust_lift.py")
    for script in ("audit_vocabulary", "component_inputs"):
        run(f"rq3/{script}.py", "--root", ".", "--out", "results/rq3/token_audit")

    if not args.skip_rq4:
        run("rq4/localize.py", "--workers", str(min(args.threads, 4)))
        run("rq4/checks_section6.py")
        run("rq4/audit_query_clues.py", "--vectors", ".cache/rq4")


if __name__ == "__main__":
    main()
