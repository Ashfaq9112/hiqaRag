"""Score dense search in pgvector on the silver and golden sets: exact search against the HNSW index.

Run:  uv run python -m evaluation.dense_score
Exact search is also scored with the correct centre and year from the test sets: a best case.
"""
import statistics
import time

import numpy as np
import psycopg
import torch
from pgvector.psycopg import register_vector
from sentence_transformers import SentenceTransformer

from db.load import connection_string
from evaluation.bm25_baseline import CHUNKS_PATH, DEPTH, SILVER_PATH, first_hit, read_jsonl, recall_at
from evaluation.embedding_score import QUERY_PROMPTS
from evaluation.golden_score import GOLDEN_PATH, topic_rank

# <=> is cosine distance (1 - similarity), so the smallest value is the closest chunk
SQL = """
SELECT chunk_id
FROM chunks
{where}
ORDER BY embedding <=> %(vector)s
LIMIT %(depth)s
"""


def search(cur: psycopg.Cursor, vector: np.ndarray, centre_id: str | None = None, year: int | None = None,
           explain: bool = False) -> list[str]:
    """Chunk ids, closest first (or the lines of the query plan if explain is True)."""
    conditions = []
    if centre_id is not None:
        conditions.append("centre_id = %(centre_id)s")
    if year is not None:
        conditions.append("extract(year FROM inspection_date) = %(year)s")
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    sql = SQL.format(where=where)   # only our own fixed text goes in here, never user input
    if explain:
        sql = "EXPLAIN " + sql
    cur.execute(sql, {"vector": vector, "depth": DEPTH, "centre_id": centre_id, "year": year})
    return [row[0] for row in cur.fetchall()]


def use_exact(cur: psycopg.Cursor) -> None:
    cur.execute("SET enable_indexscan = off")   # without this Postgres picks the HNSW index
    cur.execute("SET enable_seqscan = on")


def use_hnsw(cur: psycopg.Cursor, ef_search: int) -> None:
    cur.execute("SET enable_indexscan = on")
    cur.execute("SET enable_seqscan = off")
    cur.execute("SET hnsw.iterative_scan = strict_order")   # keep scanning until LIMIT rows are found
    cur.execute(f"SET hnsw.ef_search = {ef_search}")


def check_plan(cur: psycopg.Cursor, vector: np.ndarray, expect_hnsw: bool) -> None:
    """Stop if Postgres is not running the kind of search we think we are measuring."""
    plan = "\n".join(search(cur, vector, explain=True))
    if ("chunks_embedding_hnsw" in plan) != expect_hnsw:
        raise RuntimeError(f"unexpected query plan:\n{plan}")


def embed_questions(questions: list[dict]) -> list[np.ndarray]:
    model = SentenceTransformer("BAAI/bge-large-en-v1.5", device="cuda", model_kwargs={"dtype": torch.float32})
    return [model.encode(q["question"], normalize_embeddings=True, **QUERY_PROMPTS["bge-large"])
            for q in questions]


def print_scores(name: str, silver: list[dict], golden: list[dict], found: list[list[str]],
                 chunk_by_id: dict[str, dict]) -> None:
    """found holds the results for the silver questions first, then the golden ones."""
    silver_ranks = [first_hit(range(len(ids)), ids, set(q["label"])) for q, ids in zip(silver, found)]
    golden_ranks = []   # one list per question: the rank of each topic it needs
    for q, ids in zip(golden, found[len(silver):]):
        chunks = [chunk_by_id[i] for i in ids]
        golden_ranks.append([topic_rank(range(len(chunks)), chunks, topic) for topic in q["relevant"]])

    print(f"\n{name}")
    print("  silver  " + "  ".join(f"R@{k} {recall_at(silver_ranks, k):.3f}" for k in (1, 5, 10, 50))
          + f"  MRR {sum(1 / r for r in silver_ranks if r) / len(silver_ranks):.3f}")
    print("  golden  " + "  ".join(f"R@{k} {sum(recall_at(r, k) for r in golden_ranks) / len(golden):.3f}"
                                   for k in (5, 10, 50))
          + f"  all@5 {sum(recall_at(r, 5) == 1 for r in golden_ranks) / len(golden):.3f}")


def main() -> None:
    silver, golden = read_jsonl(SILVER_PATH), read_jsonl(GOLDEN_PATH)
    questions = silver + golden
    chunk_by_id = {c["chunk_id"]: c for c in read_jsonl(CHUNKS_PATH)}
    vectors = embed_questions(questions)   # once, so every method searches with the same vectors

    with psycopg.connect(connection_string()) as conn:
        register_vector(conn)            # must come before the cursor is created
        conn.prepare_threshold = None    # never reuse an old plan: it would hide the settings below
        cur = conn.cursor()

        exact: list[list[str]] = []
        for ef_search in (None, 40, 100, 200):   # None = exact search, which must run first
            if ef_search is None:
                use_exact(cur)
            else:
                use_hnsw(cur, ef_search)
            check_plan(cur, vectors[0], expect_hnsw=ef_search is not None)
            for vector in vectors[:40]:   # warm up, so disk reads do not distort the timing
                search(cur, vector)

            found, times = [], []
            for vector in vectors:
                start = time.perf_counter()
                found.append(search(cur, vector))
                times.append((time.perf_counter() - start) * 1000)
            if ef_search is None:
                exact = found

            print_scores("Exact" if ef_search is None else f"HNSW, ef_search {ef_search}",
                         silver, golden, found, chunk_by_id)
            same = sum(len(set(a[:5]) & set(b[:5])) / 5 for a, b in zip(exact, found)) / len(found)
            print(f"  same top 5 as exact {same:.1%}, median {statistics.median(times):.0f} ms")

        use_exact(cur)
        found = [search(cur, vector, q["expected_filters"]["centre_id"], q["expected_filters"]["year"])
                 for q, vector in zip(questions, vectors)]
        print_scores("Exact, centre and year filters", silver, golden, found, chunk_by_id)


if __name__ == "__main__":
    main()
