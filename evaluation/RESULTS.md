# Retrieval results

## 2026-12-26: keyword search and dense search in Postgres

**Setup:** 13,442 chunks from 378 reports. Silver: 179 questions. Golden: 30 questions.
Postgres 18, pgvector 1.0.0, `BAAI/bge-large-en-v1.5` (1024 dimensions, float32), HNSW index with default build settings.

**Measures**
- Silver R@k is a hit rate: the share of questions with any correct chunk in the top k.
- Silver MRR is the average of 1 / position of the first correct chunk (0 if it is not in the top 200).
- Golden R@k is subtopic recall: topics found in the top k / topics needed, averaged over questions.
- Golden all@5 is the share of questions with every needed topic in the top 5.

### No filters

| Method | Silver R@1 | Silver R@5 | Silver R@10 | Silver R@50 | Silver MRR | Golden R@5 | Golden R@10 | Golden R@50 | Golden all@5 |
|---|---|---|---|---|---|---|---|---|---|
| BM25 (Python) | 0.536 | 0.777 | 0.866 | 0.966 | 0.641 | 0.361 | 0.433 | 0.839 | 0.200 |
| `ts_rank` | 0.391 | 0.721 | 0.732 | 0.860 | 0.527 | 0.394 | 0.444 | 0.778 | 0.267 |
| **Dense, exact** | 0.553 | **0.866** | 0.905 | 0.983 | 0.686 | **0.700** | 0.783 | 0.911 | 0.567 |
| Dense, HNSW `ef_search` 40 | 0.525 | 0.804 | 0.827 | 0.905 | 0.641 | 0.622 | 0.622 | 0.750 | 0.500 |
| Dense, HNSW `ef_search` 100 | 0.559 | 0.844 | 0.872 | 0.950 | 0.679 | 0.633 | 0.683 | 0.811 | 0.500 |
| Dense, HNSW `ef_search` 200 | 0.553 | 0.860 | 0.894 | 0.972 | 0.684 | 0.667 | 0.717 | 0.844 | 0.533 |

### Correct centre and year as filters

A best case: the filters come from the test sets, not from a model reading the question.

| Method | Silver R@1 | Silver R@5 | Silver R@10 | Silver R@50 | Silver MRR | Golden R@5 | Golden R@10 | Golden R@50 | Golden all@5 |
|---|---|---|---|---|---|---|---|---|---|
| BM25 (Python) | 0.547 | 0.849 | 0.922 | 0.994 | 0.675 | 0.517 | 0.711 | 1.000 | 0.367 |
| `ts_rank` | 0.525 | 0.832 | 0.922 | 1.000 | 0.668 | 0.678 | 0.772 | 1.000 | 0.533 |
| **Dense, exact** | 0.564 | **0.883** | 0.933 | 0.994 | 0.700 | **0.761** | 0.861 | 1.000 | 0.600 |

R@50 is close to 1 here mainly because few chunks are left after filtering. HNSW was not tested with filters.

### HNSW against exact search (no filters)

| Method | Same top 5 as exact | Median time per search |
|---|---|---|
| Exact | 100% | 74 ms |
| HNSW `ef_search` 40 | 86.1% | 12 ms |
| HNSW `ef_search` 100 | 92.8% | 12 ms |
| HNSW `ef_search` 200 | 94.8% | 9 ms |

Times are from one run on a laptop and do not include embedding the question.

### BM25 against `ts_rank` at Recall@5 (sign test)

| Set | BM25 better | `ts_rank` better | p |
|---|---|---|---|
| Silver, no filters | 30 | 20 | 0.20 |
| Silver, centre and year | 19 | 16 | 0.74 |
| Golden, no filters | 5 | 5 | 1.00 |
| Golden, centre and year | 2 | 9 | 0.065 |

None is significant at 0.05. At silver Recall@1 without filters BM25 is better (41 against 15, p = 0.0007).
The two also differ in stemming, stop words and length handling, so this does not isolate the effect of word rarity.

### Conclusions

- Exact dense search is the baseline that hybrid search has to beat.
- Recommended for now: exact search instead of HNSW. It saves about 60 ms per search but loses correct chunks,
  and the reranker cannot recover a chunk it never receives. Measure again when the corpus grows.
- No measured reason yet to replace `ts_rank` with a BM25 extension.

### Pitfall

psycopg prepares repeated queries, so Postgres can keep an old plan after `enable_indexscan` or `enable_seqscan` changes.
This made HNSW look identical to exact search. Set `conn.prepare_threshold = None` when comparing plans.

### How to reproduce

- BM25: `uv run python -m evaluation.bm25_baseline`, `uv run python -m evaluation.golden_score` (add `--filters`)
- `ts_rank`: `uv run python -m evaluation.ts_rank_score`
- Dense: `uv run python -m evaluation.dense_score`
- Not in a project script yet: silver with filters for BM25 and `ts_rank`, and the sign tests (run from a temporary script).

## 2026-12-26: hybrid search (RRF)

**Setup:** `ts_rank` and exact dense search joined with Reciprocal Rank Fusion: k = 60, equal weights, top 200 from each list.
These settings were fixed before the run and not tuned. Same questions, chunks and measures as above.
MRR on golden uses the position of the first topic found.

| Set | Method | R@1 | R@5 | R@10 | R@50 | all@5 | MRR |
|---|---|---|---|---|---|---|---|
| Silver, no filters | `ts_rank` | 0.391 | 0.721 | 0.732 | 0.860 | 0.721 | 0.527 |
| | Dense, exact | 0.553 | **0.866** | 0.905 | 0.983 | 0.866 | 0.686 |
| | Hybrid | 0.575 | 0.838 | 0.899 | 0.989 | 0.838 | 0.696 |
| Golden, no filters | `ts_rank` | 0.161 | 0.394 | 0.444 | 0.778 | 0.267 | 0.348 |
| | Dense, exact | 0.172 | **0.700** | 0.783 | 0.911 | 0.567 | 0.533 |
| | Hybrid | 0.400 | 0.661 | 0.756 | 0.906 | 0.500 | 0.666 |
| Silver, centre and year | `ts_rank` | 0.525 | 0.832 | 0.922 | 1.000 | 0.832 | 0.668 |
| | Dense, exact | 0.564 | 0.883 | 0.933 | 0.994 | 0.883 | 0.700 |
| | Hybrid | 0.587 | **0.911** | 0.978 | 1.000 | 0.911 | 0.727 |
| Golden, centre and year | `ts_rank` | 0.311 | 0.678 | 0.772 | 1.000 | 0.533 | 0.629 |
| | Dense, exact | 0.183 | **0.761** | 0.861 | 1.000 | 0.600 | 0.571 |
| | Hybrid | 0.411 | 0.744 | 0.817 | 1.000 | 0.600 | 0.748 |

### Hybrid against dense (sign test: questions hybrid did better / worse, p)

| Set | R@1 | R@5 | R@10 | R@50 |
|---|---|---|---|---|
| Silver, no filters | 33 / 29, 0.70 | 12 / 17, 0.46 | 7 / 8, 1.00 | 2 / 1, 1.00 |
| Golden, no filters | 11 / 3, 0.057 | 2 / 5, 0.45 | 3 / 6, 0.51 | 1 / 3, 0.63 |
| Silver, centre and year | 25 / 21, 0.66 | 9 / 4, 0.27 | 8 / 0, 0.008 | 1 / 0, 1.00 |
| Golden, centre and year | 12 / 4, 0.077 | 2 / 4, 0.69 | 1 / 5, 0.22 | 0 / 0, 1.00 |

One of 16 comparisons is below 0.05, which can happen by chance with this many tests.

### Conclusions

- No clear gain from hybrid at Recall@5. Dense stays the baseline and hybrid stays an option.
- Hybrid and dense give a reranker about the same correct chunks in the top 50.
- Next comparison, fixed before running it: golden Recall@5, dense top 50 plus reranker against dense alone.

Reproduce: `uv run python -m evaluation.hybrid_score`. It saves every position in `evaluation/out/hybrid_ranks.json`.
