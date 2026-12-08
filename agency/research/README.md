# Customer Researcher (WS3)

Answers questions about what customers said, from 313 synthetic research documents (42 interviews, 159 post-event surveys, 112 reviews), using hybrid search (BM25 + vectors), reciprocal rank fusion, a reranker and metadata filters. Answers come back as themes with quotes, and every quote cites its source document.

## Setup (once)

```bash
gcloud auth application-default login
gcloud config set project <your-gcp-project>        # or export GOOGLE_CLOUD_PROJECT=...
uv run scripts/build_research_index.py              # embeds ~600 chunks with Vertex AI, about a minute
```

The corpus is already committed (`data/research/corpus.jsonl`). To regenerate it: `uv run scripts/generate_research_corpus.py`, then `uv run evals/build_research_gold.py` and rebuild the index.

No new dependencies: it uses `google-genai`, `google-auth` and `pydantic`, which are already in `uv.lock`. BM25 and the vector index are small pure-Python implementations (exact cosine over ~600 chunks is fast at this size).

## Try it

```bash
uv run python -m agency.research "What did guests say about the music and the wait at our grand opening?"
uv run python -m agency.research "What should we fix?" --event-id EVT-004
uv run python -m agency.research "Is the espresso good?" --doc-type review --mode hybrid --json
```

## Run the eval

```bash
uv run evals/research_eval.py --note "first full run"
```

Prints and writes `evals/results/research_retrieval.md`: recall@5 and MRR for BM25 only, vector only, hybrid (RRF) and hybrid + rerank, broken down by question type. Each run is appended to `evals/results/research_changelog.md`. Model calls (query embeddings, rerank scores) are cached in `data/research/cache/`, so reruns are cheap. Delete that folder to force fresh calls.

## Interface (proposal for the router)

Input: a sub-question and optional filters. Output: answer, sources, confidence.

```python
from agency.research import research, Filters

r = research("What did guests say about the wait?", Filters(campaign_id=["CMP-02"]))
r.answer        # markdown: summary, then numbered themes with quotes like > "..." [SRV-0047]
r.sources       # list[Source]: doc_id, chunk_id, doc_type, date, event_id, title, snippet, score
r.confidence    # 0 to 1
r.themes        # list[Theme]: theme, summary, mentions, quotes[{quote, doc_id}]  (hand these to Content Studio)
r.filters_applied
```

`AgentRequest` / `AgentResponse` are pydantic models in `agency/research/schema.py`. If the other agents return the same `answer / sources / confidence` shape, the router can treat them all alike. For the OpenAI Agents SDK, `agency/research/tool.py` exposes `search_customer_research` as a `function_tool`.

If no filters are passed, the researcher matches event and campaign names in the question ("at our grand opening" becomes `campaign_id=["CMP-02"]`, "the block party" becomes `event_id=["EVT-004"]`), using the aliases in `data/events.json`. If that leaves fewer than 3 results it searches without the filter. Pass `auto_filters=False` to turn this off.

Filters: `event_id`, `campaign_id`, `doc_type` (interview, survey, review), `date_from`, `date_to`, `min_rating`, `max_rating`. Lists mean "any of"; different fields are combined with AND.

## Events and campaigns (shared with the marketing database)

The canonical list is `data/events.json`. Survey responses and event reviews carry these ids, so the marketing DB's `campaigns` and `events` tables should use the same ids, names and dates.

| campaign_id | Campaign | Dates |
|---|---|---|
| CMP-01 | Pre-Opening Teaser | Sep 1 to Oct 1, 2026 |
| CMP-02 | Grand Opening Weekend | Oct 2 to 4 |
| CMP-03 | Friday Night Sessions | Oct 9 to Dec 18 |
| CMP-04 | Loyalty Launch | Nov 2 to Dec 20 |

| event_id | Event | Date | Type | DJ |
|---|---|---|---|---|
| EVT-001 | Pop-Up at Maria Hernandez Park | 2026-09-12 | pop_up | Kofi Lane |
| EVT-002 | Pop-Up at Knickerbocker Ave Market | 2026-09-26 | pop_up | Selector Rue |
| EVT-003 | Grand Opening Launch Party | 2026-10-02 | opening_party | Mara Vos |
| EVT-004 | Grand Opening Block Party | 2026-10-03 | opening_party | Kofi Lane |
| EVT-005 | Grand Opening Vinyl Brunch | 2026-10-04 | vinyl_session | Tomás Ibarra |
| EVT-006 to EVT-014 | Friday Night Sessions #1 to #9 | every Friday, Oct 9 to Dec 4 | dj_night | rotating, see events.json |
| EVT-015 | Friday Night Sessions #10 | 2026-12-11 (next Friday, no feedback yet) | dj_night | Selector Rue |
| EVT-016 to EVT-018 | Vinyl Sunday Listening Session #1 to #3 | Nov 8, Nov 22, Dec 6 | vinyl_session | Tomás Ibarra, Jules Okafor, Nadia Sol |

## What's planted in the corpus

Recurring themes: music too loud to talk, great espresso, long line at the opening, want more daytime sets, friendly staff, few seats and outlets for laptops, high prices, DJ praise, pastries sold out, sound quality, slow wifi, cozy vibe.

Specific facts in 2 to 4 documents each (the gold set mostly targets these): oat milk ran out at the block party, card reader down at the launch party, Nadia Sol's all-vinyl set, only one restroom, the Bassline Tonic, neighbors and late noise, family-friendly set requests, student discount, slow pour-overs, no wheelchair ramp, cardamom bun, too dark to read the menu, earplugs or a quiet room, loyalty points missing, bring-your-own-record night, rain at the market pop-up, bike rack, decaf at night, matcha too sweet, record store collab.

Ground truth is in `data/research/corpus_labels.json` (never indexed). Noise: typos, off-topic reviews, filler.

## Settings (environment variables)

| Variable | Default |
|---|---|
| `GOOGLE_CLOUD_PROJECT` | your gcloud ADC project |
| `RESEARCH_LLM_MODEL` / `RESEARCH_LLM_LOCATION` | `gemini-3.5-flash-lite` / `global` |
| `RESEARCH_EMBED_MODEL` / `RESEARCH_EMBED_LOCATION` / `RESEARCH_EMBED_DIM` | `gemini-embedding-001` / `us-central1` / `768` |
| `RESEARCH_RERANKER` | `llm` (Gemini scores the top 30), `vertex` (Vertex AI Ranking API, needs `gcloud services enable discoveryengine.googleapis.com`), or `none` |
| `RESEARCH_RERANK_K` / `RESEARCH_FINAL_K` | `30` / `10` |
