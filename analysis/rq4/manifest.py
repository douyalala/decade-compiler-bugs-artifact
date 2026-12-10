"""Record inputs and protocol used to generate the localization rankings."""

import hashlib
import json


def write_manifest(root, output):
    paths = [
        *sorted((root / "data/dataset_patch").glob("*/*.json")),
        root / "data/localization_discovery_labels.json",
        *(root / f"results/rq1/time_intervals_full_{c}.csv" for c in ("gcc", "llvm")),
    ]

    def digest(path):
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(2**20), b""):
                h.update(block)
        return h.hexdigest()

    from encode_reports import INSTRUCTION, MODEL, REVISION

    payload = {
        "input_sha256": {str(p.relative_to(root)): digest(p) for p in paths},
        "model": MODEL,
        "revision": REVISION,
        "query_instruction": INSTRUCTION,
        "chunk_tokens": 448,
        "chunk_overlap": 64,
        "neighbors": 10,
        "rrf_constant": 60,
        "bootstrap_draws": 10000,
        "bootstrap_seed": 3062025,
        "unit": "eligible source row",
        "timezone": "UTC",
    }
    (output / "inputs/manifest.json").write_text(json.dumps(payload, indent=2) + "\n")
