"""Compare the two authors' pre-discussion labels on the validation sample."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.paths import DATA_ROOT, result_dir  # noqa: E402


def read_labels(directory):
    labels = {}
    for compiler in ("gcc", "llvm"):
        with (directory / f"{compiler}.jsonl").open() as source:
            for line in source:
                row = json.loads(line)
                key = row["id"]
                if not key.startswith(compiler + "-") or key in labels:
                    raise ValueError(f"Invalid annotation key {key}")
                if row["symptom"] not in ("Crash", "Correctness", "Miscompilation",
                                           "Misoptimization", "Diagnostic", "outside"):
                    raise ValueError(f"Invalid symptom for {key}")
                if row["channel"] not in ("fuzzer", "non-fuzzer", "likely-fuzzer", "unknown"):
                    raise ValueError(f"Invalid discovery channel for {key}")
                labels[key] = row
    return labels


def main():
    directory = DATA_ROOT / "human-annotations"
    first = read_labels(directory)
    second = read_labels(directory / "second-author")
    if first.keys() != second.keys() or not first:
        raise ValueError("Both authors must cover the same nonempty sample")
    summary = {"authors": 2, "reports": len(first)}
    for field in ("symptom", "channel"):
        matches = sum(first[key][field] == second[key][field] for key in first)
        summary[field] = {"matches": matches, "percent": 100 * matches / len(first)}
    output = result_dir("discussion") / "annotation-agreement.json"
    output.write_text(json.dumps(summary, indent=2) + "\n")
    print(output, summary)


if __name__ == "__main__":
    main()
