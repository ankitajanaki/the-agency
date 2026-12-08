# Customer Researcher: retrieval eval

Run 2026-12-08 11:34 · 51 questions (filtered: 5, keyword: 21, paraphrase: 19, theme: 6)
Embeddings: gemini-embedding-001 (768d) · Reranker: llm (top 30 fused chunks) · LLM: gemini-3.5-flash-lite

| Variant | recall@5 | MRR | recall@5 filtered | recall@5 keyword | recall@5 paraphrase | recall@5 theme |
|---|---|---|---|---|---|---|
| BM25 only | 0.591 | 0.877 | 0.600 | 0.663 | 0.465 | 0.733 |
| Vector only | 0.601 | 0.844 | 0.800 | 0.599 | 0.434 | 0.967 |
| Hybrid (RRF) | 0.644 | 0.872 | 0.680 | 0.690 | 0.482 | 0.967 |
| **Hybrid + rerank** | 0.861 | 1.000 | 1.000 | 0.881 | 0.759 | 1.000 |

recall@5 = |relevant ∩ top 5 docs| / min(|relevant|, 5). MRR over the top 10 docs.
