# The Agency: MarketMind Coffee marketing assistant

A multi-agent marketing assistant for MarketMind Coffee, a fictional New York coffee shop that opened on July 10, 2026. Its main event is the **Saturday Run Club** (a 5K from the shop every Saturday at 8am). Its second is **Friday Night Sessions** (a DJ night, 8 to 11pm).

A router ([`agency/router.py`](agency/router.py)) plans which specialists each request needs, runs them in order and combines their answers into one reply:

| Specialist | What it does | Data | Docs |
|---|---|---|---|
| Insights Analyst | Answers questions about campaign, social and event performance with Text2SQL | `data/marketing.db` | [agency/insights](agency/insights/README.md) |
| Customer Researcher | Finds what customers said, as themes with cited quotes | `data/research/corpus.jsonl` | [agency/research](agency/research/README.md) |
| Content Studio | Drafts on-brand social posts, checked by rules and a critic | `data/brand/` | [agency/content](agency/content/README.md) |

All three share the same campaigns and events: `data/events.json` lists them with the ids the marketing database uses (`EVT-005` is `events.event_id` 5).

### The router: plan, run, combine

```
message (+ conversation so far)
  1. Planner agent     structured RoutePlan: route, reason, steps [agent, sub_question, uses_results_from]
  2. Runner (Python)   runs the steps in order and passes earlier results forward
  3. Combiner agent    writes one reply from the results
```

| Route | When | Example |
|---|---|---|
| `insights` | Numbers: counts, totals, rankings, comparisons | "Which campaign had the most conversions?" |
| `research` | What customers say, and why | "What do runners say about the pace?" |
| `content` | Drafting or rewriting posts | "Draft three Instagram posts for Saturday's run club" |
| `multi` | Two or more different specialists | "Which event had the best attendance? Write a post celebrating it." |
| `out_of_scope` | Greetings, thanks, anything that isn't MarketMind's marketing | "What's the weather tomorrow?" |

The planner chooses the agents. Code fixes the order and the hand-offs:
- The Customer Researcher's themes and quotes always reach a later Content Studio step as structured data, so quotes stay word for word.
- When a step lists `uses_results_from`, a small hand-off agent writes the earlier answers into its sub-question. For example, "our best-attended event" becomes the event's name, date and count.
- The hand-off agent also picks out **key facts** from earlier database results, such as "117 people came, out of 150 who RSVP'd". For a Content Studio step, these go into the brief's `key_points`, which the Content Studio must carry. Otherwise they'd only be background in the request text, and drafts could drop them.
  - Key facts come only from database results. A fact whose words come mostly from the research is dropped.
  - The hand-off agent never sees research quotes, only the themes and summaries, so it can't copy or garble them.
- The planner sometimes refers to the router's own machinery, as in "from step 1" or "{result_1}". The code treats any such mention as a dependency, so the hand-off agent rewrites it. The code then checks the rewrite and asks the hand-off agent once more if a mention is left, so specialists never see it. `uv run evals/check_handoff.py` tests the rewrites.
- The route that runs follows from the steps: two or more different agents is `multi`, and no steps is `out_of_scope`.
- Follow-ups work because the planner sees the last 12 messages of the session.

Router evals: [`evals/router_cases.json`](evals/router_cases.json) has 50 queries with expected routes, about 10 per route. They include near-misses between routes, follow-ups that need the conversation, and multi requests whose order matters. Only the planner runs, so a full pass takes about a minute:

```bash
uv run evals/run_router_evals.py --repeat 3
```

The report gives the route accuracy, agent order, hand-offs and follow-up rewrites, plus a confusion matrix of which routes get mistaken for which.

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
