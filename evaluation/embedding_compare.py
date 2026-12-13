"""Embed every chunk with each candidate model and save the vectors.

Run:  uv run python -m evaluation.embedding_compare
Writes data/embeddings/<model>.npy, <model>_ids.json and <model>_meta.json.
A model whose .npy already exists is skipped, so a stopped run can simply be restarted.
"""
import gc
import json
import time

import numpy as np
import sentence_transformers
import torch
import transformers
from sentence_transformers import SentenceTransformer

from evaluation.bm25_baseline import CHUNKS_PATH, ROOT, read_jsonl

OUT_DIR = ROOT / "data" / "embeddings"

# Qwen3 is last (the biggest, so the likeliest to run out of memory) with a smaller batch.
# Batch size changes speed and memory, not the search results.
MODELS = [
    {"name": "bge-m3", "model_id": "BAAI/bge-m3", "batch_size": 8},
    {"name": "bge-large", "model_id": "BAAI/bge-large-en-v1.5", "batch_size": 8},
    {"name": "qwen3-0.6b", "model_id": "Qwen/Qwen3-Embedding-0.6B", "batch_size": 4,
     "processor_kwargs": {"padding_side": "left"}},   # from the model card
]


def embed(spec: dict, texts: list[str], chunk_ids: list[str]) -> None:
    torch.cuda.reset_peak_memory_stats()
    # float32 for all three: float16 was about 4.7x slower with bge-m3 on the GTX 1650
    model = SentenceTransformer(
        spec["model_id"],
        device="cuda",
        model_kwargs={"dtype": torch.float32},
        processor_kwargs=spec.get("processor_kwargs"),
    )

    # chunks longer than the model's limit would be cut off silently
    token_lengths = [len(ids) for ids in model.tokenizer(texts)["input_ids"]]
    over_limit = sum(length > model.max_seq_length for length in token_lengths)
    print(f"longest chunk {max(token_lengths)} tokens, limit {model.max_seq_length}, over limit: {over_limit}")

    # No prompt here: query instructions belong to the questions only (scoring step).
    start = time.time()
    vectors = model.encode(texts, batch_size=spec["batch_size"], normalize_embeddings=True,
                           show_progress_bar=True)
    minutes = (time.time() - start) / 60

    if len(vectors) != len(chunk_ids) or not np.isfinite(vectors).all():
        raise ValueError(f"{spec['name']}: wrong number of vectors, or NaN/infinite values")

    meta = {
        "model_id": spec["model_id"],
        "dtype": "float32",
        "batch_size": spec["batch_size"],
        "minutes": round(minutes, 1),
        "peak_gpu_gb": round(torch.cuda.max_memory_allocated() / 1e9, 2),
        "dimension": int(vectors.shape[1]),
        "max_seq_length": model.max_seq_length,
        "longest_chunk_tokens": max(token_lengths),
        "chunks_over_limit": over_limit,
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "sentence_transformers": sentence_transformers.__version__,
    }
    (OUT_DIR / f"{spec['name']}_ids.json").write_text(json.dumps(chunk_ids), encoding="utf-8")
    (OUT_DIR / f"{spec['name']}_meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    np.save(OUT_DIR / f"{spec['name']}.npy", vectors)   # saved last: it marks the model as done
    print(f"done in {minutes:.0f} min, peak {meta['peak_gpu_gb']} GB, shape {vectors.shape}")

    del model


def main() -> None:
    chunks = read_jsonl(CHUNKS_PATH)
    texts = [c["embed_text"] for c in chunks]   # header + text
    chunk_ids = [c["chunk_id"] for c in chunks]
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    for spec in MODELS:
        name = spec["name"]
        print(f"\n=== {name} ===")
        if (OUT_DIR / f"{name}.npy").exists():
            saved_ids = json.loads((OUT_DIR / f"{name}_ids.json").read_text(encoding="utf-8"))
            if saved_ids != chunk_ids:
                raise ValueError(f"{name}: saved vectors belong to other chunks; delete them and rerun")
            print("already embedded, skipping")
            continue

        embed(spec, texts, chunk_ids)
        gc.collect()                 # make Python destroy the old model now
        torch.cuda.empty_cache()     # hand its GPU memory back
        print(f"GPU memory after unloading: {torch.cuda.memory_allocated() / 1e9:.2f} GB")


if __name__ == "__main__":
    main()
