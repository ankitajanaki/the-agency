# Customer Researcher (WS3)

Answers questions about what customers said, from 322 synthetic research documents about MarketMind Coffee (42 interviews, 168 post-event surveys, 112 reviews), using hybrid search (BM25 + vectors), reciprocal rank fusion, a reranker and metadata filters. Answers come back as themes with quotes, and every quote cites its source document.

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
uv run python -m agency.research "What do runners say about the Saturday Run Club pace?"
uv run python -m agency.research "What did guests say about the music at the Friday DJ nights?"
uv run python -m agency.research "What should we fix?" --event-id EVT-004
uv run python -m agency.research "Is the espresso good?" --doc-type review --mode hybrid --json
```

## Run the eval

```bash
uv run evals/research_eval.py --note "first full run"
```

Prints and writes `evals/results/research_retrieval.md`: recall@5 and MRR for BM25 only, vector only, hybrid (RRF) and hybrid + rerank, broken down by question type. Each run is appended to `evals/results/research_changelog.md`. Model calls (query embeddings, rerank scores) are cached in `data/research/cache/`, so reruns are cheap. Delete that folder to force fresh calls.

## Interface (used by the router)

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

`AgentRequest` / `AgentResponse` are pydantic models in `agency/research/schema.py`. If the other agents return the same `answer / sources / confidence` shape, the router can treat them all alike. For the OpenAI Agents SDK, `agency/research/tool.py` exposes `search_customer_research` as a `function_tool` named `customer_researcher`, which is what the router (`agency/router.py`) calls.

If no filters are passed, the researcher matches event and campaign names in the question ("at our grand opening" becomes `campaign_id=["CMP-02"]`, "the opening party" becomes `event_id=["EVT-004"]`, "the run club" becomes `campaign_id=["CMP-03"]`, "the Halloween run" becomes `event_id=["EVT-020"]`), using the aliases in `data/events.json`. A series name that many events share ("Saturday Run Club", "Friday Night Sessions") maps to its campaign, not to every event. If that leaves fewer than 3 results it searches without the filter. Pass `auto_filters=False` to turn this off.

Filters: `event_id`, `campaign_id`, `doc_type` (interview, survey, review), `date_from`, `date_to`, `min_rating`, `max_rating`. Lists mean "any of"; different fields are combined with AND.

## Events and campaigns (shared with the marketing database)

The canonical list is `data/events.json`. It mirrors the marketing database built by `scripts/generate_marketing_data.py`: `CMP-0N` is `campaigns.campaign_id` N and `EVT-0NN` is `events.event_id` NN, with the same names, dates and hosts. Survey responses and event reviews carry these ids, so research and marketing numbers can be joined.

The storyline: MarketMind Coffee, a New York coffee shop, opened on Fri Jul 10, 2026. Its main event is the **Saturday Run Club**, a 5K from the shop every Saturday at 8am. Its second is **Friday Night Sessions**, a DJ night from 8 to 11pm that loyalty members get early RSVP to.

| campaign_id | Campaign | Dates |
|---|---|---|
| CMP-01 | Pre-Opening Teaser (paid) | Jun 1 to Jul 9, 2026 |
| CMP-02 | Grand Opening Weekend | Jul 10 to 12 |
| CMP-03 | Saturday Run Club | Jul 18 to Dec 5 |
| CMP-04 | Loyalty Launch (includes Friday Night Sessions) | Sep 15 to Nov 30 |

| event_id | Event | Date | Type | Host |
|---|---|---|---|---|
| EVT-001 to EVT-003 | Pre-Opening Pop-Up #1 to #3 | Jun 6, Jun 20 (the rainy one), Jun 27 | popup | none |
| EVT-004 | Grand Opening Party | 2026-07-11 | grand_opening | DJ Crema |
| EVT-005 to EVT-025 | Saturday Run Club (21 runs) | every Saturday, Jul 18 to Dec 5; EVT-020 is the Halloween run, Oct 31 | run_club | run leaders Maya Chen, Sam Okafor, Andre Brooks, Priya Raman, Lucia Torres |
| EVT-026 to EVT-031 | Friday Night Sessions (6 nights) | Sep 18, Oct 2, Oct 9, Oct 30, Nov 6, Nov 13 | dj_night | DJs Selector Ruiz, Lo-Fi Lena |
| EVT-032 | Friday Night Sessions | 2026-12-11 (this Friday, scheduled, no feedback yet, not in the DB) | dj_night | DJ Static Bloom |
| EVT-033 | Saturday Run Club | 2026-12-12 (this Saturday, scheduled, no feedback yet, not in the DB) | run_club | Maya Chen |

## What's planted in the corpus

Recurring themes. Run club (the main story): the pace is too fast for beginners and nobody waits for the back of the group, great espresso after the run, wanting more run times (a weekday evening run, a later start), praise for the run leaders, the social side of the club, and a long wait for coffee when everyone gets back at once. Opening: the long line. DJ nights: too loud to talk, praise for the DJs, sound quality. Everywhere: friendly staff, high prices, pastries sold out, cozy room; for laptop workers, few seats and outlets and slow wifi.

Specific facts in 2 to 4 documents each (the gold set mostly targets these): oat milk ran out at the opening party, card reader down at the opening party, the Halloween costume run, only one restroom, the Finish Line Tonic, neighbors and late noise after the DJ nights, requests for a stroller-friendly or kids' run, student discount, slow pour-overs, no wheelchair ramp, cardamom bun, too dark to read the menu on Friday nights, earplugs or a quiet room, loyalty points missing, nowhere to leave bags during the run, no water at the finish, rain at the second pop-up, bike rack, decaf at night, matcha too sweet, a running store collab.

Ground truth is in `data/research/corpus_labels.json` (never indexed). Noise: typos, off-topic reviews, filler.

## Settings (environment variables)

| Variable | Default |
|---|---|
| `GOOGLE_CLOUD_PROJECT` | your gcloud ADC project |
| `RESEARCH_LLM_MODEL` / `RESEARCH_LLM_LOCATION` | `gemini-3.5-flash-lite` / `global` |
| `RESEARCH_EMBED_MODEL` / `RESEARCH_EMBED_LOCATION` / `RESEARCH_EMBED_DIM` | `gemini-embedding-001` / `us-central1` / `768` |
| `RESEARCH_RERANKER` | `llm` (Gemini scores the top 30), `vertex` (Vertex AI Ranking API, needs `gcloud services enable discoveryengine.googleapis.com`), or `none` |
| `RESEARCH_RERANK_K` / `RESEARCH_FINAL_K` | `30` / `10` |
