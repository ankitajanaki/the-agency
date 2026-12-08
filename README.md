# The Agency: MarketMind Coffee marketing assistant

A multi-agent marketing assistant for MarketMind Coffee, a fictional New York coffee shop that opened on July 10, 2026. Its main event is the **Saturday Run Club** (a 5K from the shop every Saturday at 8am). Its second is **Friday Night Sessions** (a DJ night, 8 to 11pm).

A router ([`agency/router.py`](agency/router.py)) sends each request to one or more specialists and combines their answers:

| Specialist | What it does | Data | Docs |
|---|---|---|---|
| Insights Analyst | Answers questions about campaign, social and event performance with Text2SQL | `data/marketing.db` | [agency/insights](agency/insights/README.md) |
| Customer Researcher | Finds what customers said, as themes with cited quotes | `data/research/corpus.jsonl` | [agency/research](agency/research/README.md) |
| Content Studio | Drafts on-brand social posts, checked by rules and a critic | `data/brand/` | [agency/content](agency/content/README.md) |

All three share the same campaigns and events: `data/events.json` lists them with the ids the marketing database uses (`EVT-005` is `events.event_id` 5).

## Setup (once)

```bash
gcloud auth application-default login
uv run scripts/generate_marketing_data.py        # data/marketing.db
uv run agency/insights/build_mappings.py         # data/marketing_mappings.json
uv run scripts/build_research_index.py           # data/research/index (embeddings)
```

## Run

```bash
uv run app.py                                    # then open http://localhost:8000
uv run -m agency "Which campaign brought the most repeat visits?"
uv run -m agency "What do runners say about the run club? Then draft an Instagram post for this Saturday's run."
```
