"""Score BM25 on the golden set: no embeddings.

Run:  uv run python -m evaluation.golden_score             (search all chunks)
      uv run python -m evaluation.golden_score --filters   (correct centre and year only: a best case)
Subtopic recall@k = topics found in the top k / topics the question needs, averaged over questions.
A chunk covers a topic if it matches ANY of the topic's labels AND contains that label's quote.
"""
import sys

from evaluation.bm25_baseline import BM25, CHUNKS_PATH, DEPTH, ROOT, base_key, read_jsonl

GOLDEN_PATH = ROOT / "evaluation" / "data" / "golden.jsonl"


def squash(text: str) -> str:
    """Turn line breaks and repeated spaces into single spaces, so quotes still match."""
    return " ".join(text.split())


def covers(chunk: dict, topic: dict) -> bool:
    return any(
        base_key(chunk["chunk_id"]) == answer["label"] and squash(answer["quote"]) in squash(chunk["embed_text"])
        for answer in topic["any_of"]
    )


def passes(chunk: dict, filters: dict) -> bool:
    if chunk["centre_id"] != filters["centre_id"]:
        return False
    year = filters["year"]
    return year is None or chunk["inspection_date"].startswith(str(year))


def topic_rank(order: list[int], chunks: list[dict], topic: dict) -> int | None:
    """Position of the first chunk that covers the topic, or None if not in the top DEPTH."""
    for position, i in enumerate(order[:DEPTH], 1):
        if covers(chunks[i], topic):
            return position
    return None


def recall_at(ranks: list[int | None], k: int) -> float:
    """One question: the share of its topics found in the top k."""
    return sum(1 for r in ranks if r is not None and r <= k) / len(ranks)


def main() -> None:
    use_filters = "--filters" in sys.argv
    chunks = read_jsonl(CHUNKS_PATH)
    questions = read_jsonl(GOLDEN_PATH)
    index = BM25([c["embed_text"] for c in chunks])

    results: dict[str, list[int | None]] = {}   # question_id -> one rank per topic
    for q in questions:
        order = index.rank(q["question"])
        if use_filters:
            order = [i for i in order if passes(chunks[i], q["expected_filters"])]
        results[q["question_id"]] = [topic_rank(order, chunks, topic) for topic in q["relevant"]]

    n = len(questions)
    print(f"Filters: {'centre and year' if use_filters else 'none'}")
    print(f"{n} questions, {sum(len(r) for r in results.values())} topics, {len(chunks)} chunks")
    for k in (5, 10, 50):
        print(f"Subtopic recall@{k}: {sum(recall_at(r, k) for r in results.values()) / n:.3f}")
    print(f"All topics in top 5: {sum(recall_at(r, 5) == 1 for r in results.values()) / n:.3f}")

    print(f"\nTopics missed in the top 5 (position, '-' = not in the top {DEPTH})")
    for q in questions:
        for topic, rank in zip(q["relevant"], results[q["question_id"]]):
            if rank is None or rank > 5:
                print(f"  {q['question_id']}  {rank or '-':>4}  {topic['topic']}")


if __name__ == "__main__":
    main()
