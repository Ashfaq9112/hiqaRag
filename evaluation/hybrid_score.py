"""Score hybrid search (ts_rank + exact dense search, joined with RRF) on the silver and golden sets.

Run:  uv run python -m evaluation.hybrid_score
The filters are the correct centre and year from the test sets: a best case.
Writes evaluation/out/hybrid_ranks.json (positions of the correct chunks per question, per method).
"""
import json
import math
from collections import defaultdict

import psycopg
from pgvector.psycopg import register_vector

from db.load import connection_string
from evaluation import dense_score, ts_rank_score
from evaluation.bm25_baseline import CHUNKS_PATH, ROOT, SILVER_PATH, first_hit, read_jsonl, recall_at
from evaluation.golden_score import GOLDEN_PATH, topic_rank

RANKS_PATH = ROOT / "evaluation" / "out" / "hybrid_ranks.json"
RRF_K = 60   # the usual constant, fixed before the run and not tuned on our questions


def rrf(rankings: list[list[str]]) -> list[str]:
    """Join ranked lists of chunk ids: each list gives a chunk 1 / (RRF_K + position) points."""
    points: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for position, chunk_id in enumerate(ranking, 1):
            points[chunk_id] += 1 / (RRF_K + position)
    return sorted(points, key=lambda chunk_id: (-points[chunk_id], chunk_id))   # chunk_id breaks ties


def positions(question: dict, found: list[str], chunk_by_id: dict[str, dict]) -> list[int | None]:
    """Golden: the position of each topic. Silver: one position, the first correct chunk."""
    if "relevant" in question:
        chunks = [chunk_by_id[i] for i in found]
        return [topic_rank(range(len(chunks)), chunks, topic) for topic in question["relevant"]]
    return [first_hit(range(len(found)), found, set(question["label"]))]


def sign_test(wins: int, losses: int) -> float:
    """Two-sided p-value: how often a fair coin gives a split at least this uneven."""
    n = wins + losses
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n)


def print_scores(title: str, ranks: dict[str, list[list[int | None]]]) -> None:
    print(f"\n{title} ({len(ranks['hybrid'])} questions)")
    print(f"{'method':10}{'R@1':>8}{'R@5':>8}{'R@10':>8}{'R@50':>8}{'all@5':>8}{'MRR':>8}")
    for name, per_question in ranks.items():
        n = len(per_question)
        row = [sum(recall_at(r, k) for r in per_question) / n for k in (1, 5, 10, 50)]
        row.append(sum(recall_at(r, 5) == 1 for r in per_question) / n)
        # position of the first correct chunk; on golden that is the first topic found
        row.append(sum(max((1 / p for p in r if p), default=0) for r in per_question) / n)
        print(f"{name:10}" + "".join(f"{v:8.3f}" for v in row))

    pairs = [(recall_at(h, 5), recall_at(d, 5)) for h, d in zip(ranks["hybrid"], ranks["dense"])]
    wins, losses = sum(h > d for h, d in pairs), sum(h < d for h, d in pairs)
    print(f"R@5, hybrid against dense: {wins} better, {losses} worse, p = {sign_test(wins, losses):.3f}")


def main() -> None:
    sets = {"silver": read_jsonl(SILVER_PATH), "golden": read_jsonl(GOLDEN_PATH)}
    chunk_by_id = {c["chunk_id"]: c for c in read_jsonl(CHUNKS_PATH)}
    all_vectors = dense_score.embed_questions(sets["silver"] + sets["golden"])   # one call loads the model once
    n_silver = len(sets["silver"])
    vectors = {"silver": all_vectors[:n_silver], "golden": all_vectors[n_silver:]}
    saved: dict[str, dict] = {}

    with psycopg.connect(connection_string()) as conn:
        register_vector(conn)            # must come before the cursor is created
        conn.prepare_threshold = None
        cur = conn.cursor()
        dense_score.use_exact(cur)
        dense_score.check_plan(cur, vectors["silver"][0], expect_hnsw=False)

        for use_filters in (False, True):
            for set_name, questions in sets.items():
                ranks: dict[str, list[list[int | None]]] = {"ts_rank": [], "dense": [], "hybrid": []}
                for q, vector in zip(questions, vectors[set_name]):
                    centre_id = q["expected_filters"]["centre_id"] if use_filters else None
                    year = q["expected_filters"]["year"] if use_filters else None
                    keyword = ts_rank_score.search(cur, q["question"], centre_id, year)
                    dense = dense_score.search(cur, vector, centre_id, year)
                    for name, found in (("ts_rank", keyword), ("dense", dense), ("hybrid", rrf([dense, keyword]))):
                        ranks[name].append(positions(q, found, chunk_by_id))

                title = f"{set_name}, {'centre and year filters' if use_filters else 'no filters'}"
                print_scores(title, ranks)
                saved[title] = {q["question_id"]: {name: r[i] for name, r in ranks.items()}
                                for i, q in enumerate(questions)}

    RANKS_PATH.write_text(json.dumps(saved, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
