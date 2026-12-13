"""Score the saved chunk vectors on the golden set, next to BM25, with and without filters.

Run:  uv run python -m evaluation.golden_embedding_score
Same measures as evaluation.golden_score. This confirms the choice made on the silver set; it does not make it.
"""
import gc
import json

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

from evaluation.bm25_baseline import BM25, CHUNKS_PATH, read_jsonl
from evaluation.embedding_compare import MODELS, OUT_DIR
from evaluation.embedding_score import QUERY_PROMPTS
from evaluation.golden_score import GOLDEN_PATH, passes, recall_at, topic_rank


def model_orders(spec: dict, questions: list[dict], chunk_ids: list[str]) -> list[np.ndarray]:
    """For every question, all chunk positions sorted best first."""
    name = spec["name"]
    saved_ids = json.loads((OUT_DIR / f"{name}_ids.json").read_text(encoding="utf-8"))
    if saved_ids != chunk_ids:
        raise ValueError(f"{name}: saved vectors belong to other chunks; rerun embedding_compare")
    chunk_vectors = np.load(OUT_DIR / f"{name}.npy")

    model = SentenceTransformer(spec["model_id"], device="cuda", model_kwargs={"dtype": torch.float32},
                                processor_kwargs=spec.get("processor_kwargs"))
    query_vectors = model.encode([q["question"] for q in questions], batch_size=1,
                                 normalize_embeddings=True, **QUERY_PROMPTS[name])
    return [np.argsort(-(chunk_vectors @ v), kind="stable") for v in query_vectors]


def main() -> None:
    chunks = read_jsonl(CHUNKS_PATH)
    questions = read_jsonl(GOLDEN_PATH)
    chunk_ids = [c["chunk_id"] for c in chunks]

    bm25 = BM25([c["embed_text"] for c in chunks])
    orders = {"bm25": [bm25.rank(q["question"]) for q in questions]}
    for spec in MODELS:
        orders[spec["name"]] = model_orders(spec, questions, chunk_ids)
        gc.collect()
        torch.cuda.empty_cache()

    n = len(questions)
    for use_filters in (False, True):
        print(f"\nFilters: {'centre and year' if use_filters else 'none'}  ({n} questions)")
        print(f"{'method':12}{'R@5':>8}{'R@10':>8}{'R@50':>8}{'all@5':>8}")
        for name, per_question in orders.items():
            ranks = []   # one list per question: the rank of each topic it needs
            for q, order in zip(questions, per_question):
                if use_filters:
                    order = [i for i in order if passes(chunks[i], q["expected_filters"])]
                ranks.append([topic_rank(order, chunks, topic) for topic in q["relevant"]])
            row = [sum(recall_at(r, k) for r in ranks) / n for k in (5, 10, 50)]
            row.append(sum(recall_at(r, 5) == 1 for r in ranks) / n)
            print(f"{name:12}" + "".join(f"{v:8.3f}" for v in row))


if __name__ == "__main__":
    main()
