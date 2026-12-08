# Customer Researcher: retrieval eval

Run 2026-12-07 21:15 · 48 questions (filtered: 5, keyword: 20, paraphrase: 18, theme: 5)
Embeddings: gemini-embedding-001 (768d) · Reranker: llm (top 30 fused chunks) · LLM: gemini-3.5-flash-lite

| Variant | recall@5 | MRR | recall@5 filtered | recall@5 keyword | recall@5 paraphrase | recall@5 theme |
|---|---|---|---|---|---|---|
| BM25 only | 0.560 | 0.834 | 0.440 | 0.642 | 0.435 | 0.800 |
| Vector only | 0.526 | 0.797 | 0.720 | 0.562 | 0.310 | 0.960 |
| Hybrid (RRF) | 0.564 | 0.789 | 0.640 | 0.579 | 0.417 | 0.960 |
| **Hybrid + rerank** | 0.835 | 0.974 | 0.920 | 0.858 | 0.741 | 1.000 |

recall@5 = |relevant ∩ top 5 docs| / min(|relevant|, 5). MRR over the top 10 docs.
