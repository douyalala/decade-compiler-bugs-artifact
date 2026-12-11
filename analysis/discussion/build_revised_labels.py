#!/usr/bin/env python3
"""Rebuild the revised fuzzer/non-fuzzer labels the manuscript reports.

The published classifier in ``results/rq2`` only uses reporter identity, report
keywords and fix-commit markers. The Discussion section reports a revision on
top of it: an issue counts as fuzzer-found when the published prediction says so
*or* when the issue appears in the attributed-discovery catalogue in
``analysis/common/discovery_sources.json``.

The output keeps the published file's schema so the existing RQ2 analysis
scripts read it unchanged; it lives under ``results/discussion`` so the
published numbers stay where they are.

    python3 analysis/discussion/build_revised_labels.py
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from common.paths import DATA_ROOT, RESULTS_ROOT, result_dir  # noqa: E402

CATALOGUE = HERE.parent / "common" / "discovery_sources.json"
PUBLISHED = RESULTS_ROOT / "rq2" / "fuzzer_user_classification_full.json"
OUT = result_dir("discussion")
TARGET = OUT / "fuzzer_user_classification_full.json"


def alias(row):
    """Bugzilla id an LLVM GitHub issue migrated from, when the header states it."""
    body = next((value["Text"] for value in row["comment_details"] if value["ID"] == "body"), "")
    header = body.split("## Extended Description", 1)[0][:4000]
    found = re.search(r"(?im)^\s*\|\s*Bugzilla Link\s*\|\s*(?:\[)?(\d+)\b", header)
    value = str(row.get("bz_id") or "")
    if found:
        return found[1] if not value or value == found[1] else None
    return None


def crosswalk():
    """GitHub issue number -> Bugzilla id, only where the migration is unambiguous."""
    seen = defaultdict(list)
    for shard in sorted((DATA_ROOT / "dataset_full" / "llvm").glob("*.json")):
        for row in json.loads(shard.read_bytes()):
            number = row["instance_id"].removeprefix("issue-")
            bugzilla = alias(row)
            if bugzilla:
                seen[bugzilla].append(number)
    return {numbers[0]: bugzilla for bugzilla, numbers in seen.items() if len(numbers) == 1}


def main():
    catalogue = json.loads(CATALOGUE.read_text())["issues"]
    published = json.loads(PUBLISHED.read_text())
    mapped = crosswalk()
    revised = {}
    for compiler, records in published.items():
        rows = []
        for record in records:
            number = record["instance_id"].removeprefix("issue-")
            keys = [f"gcc:{number}"] if compiler == "GCC" else [f"llvm-gh:{number}"]
            if compiler != "GCC" and number in mapped:
                keys.append(f"llvm-bz:{mapped[number]}")
            matched = [key for key in keys if key in catalogue]
            rows.append(dict(record, is_fuzzer=bool(matched) or record["is_fuzzer"],
                             registry_keys=matched))
        revised[compiler] = rows
    TARGET.write_text(json.dumps(revised, indent=1) + "\n")
    for compiler, rows in revised.items():
        print(f"{compiler}: {sum(r['is_fuzzer'] for r in rows)} fuzzer-found of {len(rows)}"
              f" ({sum(1 for r in rows if r['registry_keys'])} added by attribution)")
    print(f"-> {TARGET}")


if __name__ == "__main__":
    main()
