"""Prepare eligible reports and cache frozen BGE document and query vectors."""

import hashlib
import json
import pickle

import localization_data as data
import numpy as np

MODEL = "BAAI/bge-large-en-v1.5"
REVISION = "d4aa6901d3a41ba39fb536a557fa166f842b0e09"
INSTRUCTION = "Represent this sentence for searching relevant passages: "


def encode(texts, role, shards, tokenizer, model, device, empty_is_zero):
    import torch

    prefix = (
        tokenizer.encode(INSTRUCTION, add_special_tokens=False)
        if role == "query"
        else []
    )
    vectors = np.zeros((len(texts), model.config.hidden_size), np.float32)
    counts = np.zeros(len(texts), dtype=np.int32)
    for shard in range(shards):
        chunks = []
        for i in range(shard, len(texts), shards):
            tokens = tokenizer.encode(
                texts[i], add_special_tokens=False, truncation=False
            )
            for start in range(0, max(len(tokens), 1), 384):
                chunks.append((i, tokens[start : start + 448]))
                if start + 448 >= len(tokens):
                    break
        for start in range(0, len(chunks), 32):
            batch = chunks[start : start + 32]
            seq = [
                tokenizer.build_inputs_with_special_tokens(prefix + t) for _, t in batch
            ]
            tensor = tokenizer.pad(
                {"input_ids": seq}, padding=True, return_tensors="pt"
            ).to(device)
            with torch.inference_mode():
                values = (
                    torch.nn.functional.normalize(
                        model(**tensor).last_hidden_state[:, 0].float(), dim=1
                    )
                    .cpu()
                    .tolist()
                )
            for (idx, _), val in zip(batch, values):
                counts[idx] += 1
                vectors[idx] += np.asarray(val, np.float32)
    vectors /= counts[:, None]
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    if empty_is_zero:
        vectors[[not t.strip() for t in texts]] = 0
    return vectors


def prepare(cache):
    import torch
    from transformers import AutoModel, AutoTokenizer

    cache.mkdir(exist_ok=True, parents=True)
    model = None
    device = "cuda" if torch.cuda.is_available() else "cpu"
    for c in ("gcc", "llvm"):
        d = data.prepare_compiler(c)
        with (cache / f"{c}.pickle").open("wb") as f:
            pickle.dump(d, f)
        for channel, field, shards in [
            ("embeddings", "query_text", 4),
            ("fingerprint", "struct_text", 1),
        ]:
            texts = [r[field] for r in d["records"]]
            digest = hashlib.sha256(
                json.dumps([REVISION, INSTRUCTION, 448, 64, shards, texts]).encode()
            ).hexdigest()
            marker = cache / f"{channel}_{c}.sha256"
            paths = [
                cache / f"{channel}_{c}_{role}.npy" for role in ("document", "query")
            ]
            if (
                marker.exists()
                and marker.read_text() == digest
                and all(p.exists() for p in paths)
            ):
                continue
            marker.unlink(missing_ok=True)
            if model is None:
                tokenizer = AutoTokenizer.from_pretrained(MODEL, revision=REVISION)
                model = (
                    AutoModel.from_pretrained(
                        MODEL,
                        revision=REVISION,
                        torch_dtype=torch.float16
                        if device == "cuda"
                        else torch.float32,
                        attn_implementation="sdpa",
                    )
                    .to(device)
                    .eval()
                )
            for role, path in zip(("document", "query"), paths):
                np.save(
                    path,
                    encode(
                        texts,
                        role,
                        shards,
                        tokenizer,
                        model,
                        device,
                        channel == "fingerprint",
                    ),
                )
            marker.write_text(digest)
