# Evaluation sources

Checked 2026-11-26. Used to review the golden set and evaluation plan.
"Read" = the page was opened (through a summarising fetch tool). "Summary only" = only a search summary was seen,
so open the source before quoting it.

## Read
| Source | What it helped with |
|---|---|
| [Anthropic: Demystifying evals for AI agents](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) | Start with 20-50 tasks from real failures; grade the result more than the path; multiple trials; balanced cases; capability vs regression evals; read transcripts |
| [Hamel and Shankar: evaluating RAG](https://hamel.dev/blog/posts/evals-faq/how-should-i-approach-evaluating-my-rag-system.html) | Debug retrieval first (Recall@k, Precision@k, MRR); judge generation separately; synthetic questions |
| [Hamel and Shankar: agentic workflows](https://hamel.dev/blog/posts/evals-faq/how-do-i-evaluate-agentic-workflows.html) | First check the user's goal, then steps: tool choice, parameters, errors |
| [Hamel and Shankar: how many examples](https://hamel.dev/blog/posts/evals-faq/how-many-examples-do-i-need-for-an-eval.html) | Repeatable eval sets often grow to 100+; train/dev/test splits |
| [Hamel and Shankar: trusting an automated eval](https://hamel.dev/blog/posts/evals-faq/how-do-i-know-if-i-can-trust-my-automated-eval.html) | Check LLM judges against human labels (TPR, TNR); overfitting |
| [Hamel and Shankar: CI vs production](https://hamel.dev/blog/posts/evals-faq/how-are-evaluations-used-differently-in-cicd-vs-monitoring-production.html) | Prefer fixed checks over LLM judges in CI; sample live traffic in production |
| [Azure: RAG preparation phase](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-preparation-phase) | Generated questions reviewed by an expert; real user questions; unanswerable questions |
| [Azure: information retrieval](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-information-retrieval) | Precision@k, Recall@k, MRR; test answerable and unanswerable queries; filters; reranking |
| [Azure: design and evaluation](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-solution-design-and-evaluation-guide) | Evaluate each step and the end result; record settings and results |
| [Ragas: metrics list](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/) | Names of the RAG and agent metrics |
| [Ragas: agent metrics](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/agents/) | Tool call accuracy, Tool call F1, Agent goal accuracy |
| [Ragas: context precision](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_precision/) | Versions with and without a reference, including ID-based |

## Summary only
| Source | What it may help with |
|---|---|
| [HotpotQA retrieval paper](https://arxiv.org/pdf/2102.03741) | "All required passages found" metric |
| [Paired bootstrap example](https://arxiv.org/pdf/2607.16848) | Comparing two setups question by question |

## Not found
- Guidance on evaluating "latest" questions (the year rule is our own design).
- A recommended k, or a retrieval/golden set size split like 40/15/10 (our own choices).
