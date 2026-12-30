"""Score Postgres ts_rank on the silver set, and on the golden set with and without filters.

Run:  uv run python -m evaluation.ts_rank_score
The golden filters are the correct centre and year from the test set: a best case.
"""
import psycopg

from db.load import connection_string
from evaluation.bm25_baseline import (CHUNKS_PATH, DEPTH, SILVER_PATH, first_hit, read_jsonl, recall_at,
                                      tokenize)
from evaluation.golden_score import GOLDEN_PATH, topic_rank

SQL = """
SELECT chunk_id
FROM chunks, to_tsquery('english', %(query)s) AS q
WHERE tsv @@ q
  AND (%(centre_id)s::text IS NULL OR centre_id = %(centre_id)s)
  AND (%(year)s::int IS NULL OR extract(year FROM inspection_date) = %(year)s)
ORDER BY ts_rank(tsv, q) DESC, chunk_id
LIMIT %(depth)s
"""


def search(cur: psycopg.Cursor, question: str, centre_id: str | None = None,
           year: int | None = None) -> list[str]:
    """Chunk ids, best first. A filter left as None is not applied."""
    query = " | ".join(tokenize(question))   # | means OR: one matching word is enough
    cur.execute(SQL, {"query": query, "centre_id": centre_id, "year": year, "depth": DEPTH})
    rows = cur.fetchall()
    return [row[0] for row in rows]   # each row is a tuple: ("MON-...",) -> "MON-..."


def score_silver(cur: psycopg.Cursor) -> None:
    questions = read_jsonl(SILVER_PATH)
    ranks = []
    for q in questions:
        found = search(cur, q["question"])
        ranks.append(first_hit(range(len(found)), found, set(q["label"])))

    print(f"Silver, no filters ({len(questions)} questions)")
    for k in (1, 5, 10, 50):
        print(f"Recall@{k}: {recall_at(ranks, k):.3f}")
    print(f"MRR: {sum(1 / r for r in ranks if r) / len(ranks):.3f}")


def score_golden(cur: psycopg.Cursor, use_filters: bool) -> None:
    questions = read_jsonl(GOLDEN_PATH)
    chunk_by_id = {c["chunk_id"]: c for c in read_jsonl(CHUNKS_PATH)}   # topic_rank needs the chunk text
    results = []   # one list per question: the rank of each topic it needs
    for q in questions:
        filters = q["expected_filters"] if use_filters else {}
        found = [chunk_by_id[i] for i in search(cur, q["question"], **filters)]
        results.append([topic_rank(range(len(found)), found, topic) for topic in q["relevant"]])

    n = len(questions)
    print(f"\nGolden, {'centre and year filters' if use_filters else 'no filters'} ({n} questions)")
    for k in (5, 10, 50):
        print(f"Subtopic recall@{k}: {sum(recall_at(r, k) for r in results) / n:.3f}")
    print(f"All topics in top 5: {sum(recall_at(r, 5) == 1 for r in results) / n:.3f}")


def main() -> None:
    with psycopg.connect(connection_string()) as conn, conn.cursor() as cur:
        score_silver(cur)
        score_golden(cur, use_filters=False)
        score_golden(cur, use_filters=True)


if __name__ == "__main__":
    main()
