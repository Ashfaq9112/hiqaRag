"""Score the saved chunk vectors on the silver questions, next to BM25.

Run:  uv run python -m evaluation.embedding_score     (needs embedding_compare to have run first)
Recall@k and ranks are computed by the same functions as the BM25 baseline, so methods are comparable.
Writes evaluation/out/embedding_ranks.json (rank of the first correct chunk per question, per method).
"""
import gc
import json
import time
from collections import defaultdict

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

from evaluation.bm25_baseline import (BM25, CHUNKS_PATH, ROOT, SILVER_PATH, first_hit, read_jsonl,
                                      recall_at)
from evaluation.embedding_compare import MODELS, OUT_DIR

RANKS_PATH = ROOT / "evaluation" / "out" / "embedding_ranks.json"

# Instructions added to QUESTIONS only, as each model card says. Chunks were embedded without any.
QUERY_PROMPTS = {
    "bge-m3": {},
    "bge-large": {"prompt": "Represent this sentence for searching relevant passages: "},
    "qwen3-0.6b": {"prompt_name": "query"},
}


def model_ranks(spec: dict, questions: list[dict], chunk_ids: list[str]) -> tuple[list[int | None], float]:
    """Rank of the first correct chunk for every question, and the average ms to embed one question."""
    name = spec["name"]
    saved_ids = json.loads((OUT_DIR / f"{name}_ids.json").read_text(encoding="utf-8"))
    if saved_ids != chunk_ids:
        raise ValueError(f"{name}: saved vectors belong to other chunks; rerun embedding_compare")
    chunk_vectors = np.load(OUT_DIR / f"{name}.npy")

    model = SentenceTransformer(spec["model_id"], device="cuda", model_kwargs={"dtype": torch.float32},
                                processor_kwargs=spec.get("processor_kwargs"))
    model.encode("warm up", **QUERY_PROMPTS[name])   # the first call is slow, keep it out of the timing

    start = time.time()
    query_vectors = [model.encode(q["question"], normalize_embeddings=True, **QUERY_PROMPTS[name])
                     for q in questions]   # one at a time, like real users
    ms_per_query = (time.time() - start) / len(questions) * 1000

    ranks = []
    for question, query_vector in zip(questions, query_vectors):
        scores = chunk_vectors @ query_vector          # cosine similarity: all vectors have length 1
        order = np.argsort(-scores, kind="stable")     # chunk positions, best first
        ranks.append(first_hit(order, chunk_ids, set(question["label"])))
    return ranks, ms_per_query


def mrr(ranks: list[int | None]) -> float:
    return sum(1 / r for r in ranks if r is not None) / len(ranks)


def main() -> None:
    chunks = read_jsonl(CHUNKS_PATH)
    questions = read_jsonl(SILVER_PATH)
    chunk_ids = [c["chunk_id"] for c in chunks]

    bm25 = BM25([c["embed_text"] for c in chunks])
    results = {"bm25": [first_hit(bm25.rank(q["question"]), chunk_ids, set(q["label"])) for q in questions]}

    query_ms = {}
    for spec in MODELS:
        results[spec["name"]], query_ms[spec["name"]] = model_ranks(spec, questions, chunk_ids)
        gc.collect()
        torch.cuda.empty_cache()

    print(f"{len(questions)} questions, {len(chunks)} chunks\n")
    print(f"{'method':12}" + "".join(f"{h:>8}" for h in ("R@1", "R@5", "R@10", "R@50", "MRR", "ms/q")))
    for name, ranks in results.items():
        row = [recall_at(ranks, k) for k in (1, 5, 10, 50)] + [mrr(ranks)]
        ms = f"{query_ms[name]:8.0f}" if name in query_ms else f"{'-':>8}"
        print(f"{name:12}" + "".join(f"{v:8.3f}" for v in row) + ms)

    positions = defaultdict(list)   # chunk type -> positions of its questions
    for i, q in enumerate(questions):
        positions[q["chunk_type"]].append(i)
    print("\nRecall@5 by chunk type")
    print(f"{'type':20}{'n':>4}" + "".join(f"{name:>12}" for name in results))
    for chunk_type, idx in positions.items():
        print(f"{chunk_type:20}{len(idx):4}"
              + "".join(f"{recall_at([ranks[i] for i in idx], 5):12.2f}" for ranks in results.values()))

    per_question = {q["question_id"]: {name: ranks[i] for name, ranks in results.items()}
                    for i, q in enumerate(questions)}
    RANKS_PATH.write_text(json.dumps(per_question, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
