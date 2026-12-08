# Retrieval results

Chunks: 13,442 (378 reports, 352 centres).

## BM25 baseline, 2026-12-08

Our own BM25 in `evaluation/bm25_baseline.py` (k1 = 1.2, b = 0.75, no stemming), over `embed_text`.

### Golden set (30 questions, 53 topics)

`uv run python -m evaluation.golden_score` (add `--filters` for the second column)

| Measure | No filters | Correct centre and year |
|---|---|---|
| Subtopic recall@5 | 0.361 | 0.517 |
| Subtopic recall@10 | 0.433 | 0.711 |
| Subtopic recall@50 | 0.839 | 1.000 |
| All topics in top 5 | 0.200 | 0.367 |

- Subtopic recall@k: topics found in the top k / topics the question needs, averaged over questions
  (S-recall, Zhai, Cohen and Lafferty, SIGIR 2003). A chunk covers a topic if it has one of the topic's
  labels and contains that label's quote.
- Filtered is a best case: the filters come from the labels, not from reading the question.
- Filtered recall@50 says little: 19 to 56 chunks (average 34) are left after filtering.

### Silver set (179 questions, no filters)

`uv run python -m evaluation.bm25_baseline`

| k | 1 | 5 | 10 | 50 |
|---|---|---|---|---|
| Recall (any correct label in top k) | 0.536 | 0.777 | 0.866 | 0.966 |

Recall@5 by chunk type: summary 0.91, provider_response 0.83, about 0.80, finding 0.79,
compliance_item 0.74, narrative 0.58.

### Limits

- Golden is small: one question moves the average by about 3 points.
- 26 golden questions were written after reading the passage, 4 without.
- Rough word check (common words, centre names and years removed): 25% of a golden question's words appear
  in its answer chunk, against 55% for silver. The two sets' scores are not directly comparable.
