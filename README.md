# The Agency

### *An agentic marketing platform*

**Live app: https://the-agency-git-629884666121.europe-west1.run.app/**

The Agency is a small marketing team made of agents, built for owners of local businesses or small startups who don't have an in-house or external marketing team. As a user, you can ask it a question or give it a brief, and it works out who on the "team" should handle it: an analyst who queries your marketing data, a researcher who reads what customers have said, or a content studio (specialist) that drafts social media posts. However, nothing gets posted until a person approves it. As in-person events and pop-ups gain more traction, we wanted a way for businesses to feature and curate such experiences.

The demo client is MarketMind Coffee, a fictional coffee shop in New York that opened on July 10, 2026. Their big weekly event is a Saturday Run Club (a 5K from the shop at 8am), and its second is Friday Night Sessions, a DJ night. The data runs to December 6, and the app treats December 8 as "today", so "this Saturday" means Saturday, December 12.

## How it fits together

```
                       you (web console or Assistant chat)
                                     |
                         Router  (agency/router.py)
              plan the steps -> run them in order -> write one reply
             /                        |                         \
   Insights Analyst            Customer Researcher            Content Studio
   Text2SQL over               hybrid search over 322         generator + critic,
   data/marketing.db           interviews, surveys, reviews   brand rules, human approval
```

The planner agent returns a structured plan (which agents, in what order, and which step needs an earlier step's answer). Plain Python runs the steps. When one step depends on another, a small hand-off agent rewrites the next question with the real facts ("our best-attended event" becomes "the Grand Opening Party on July 11, 117 of 150 RSVPs showed up"), and those facts become required points for the Content Studio. Research quotes go to the Content Studio as structured data, so they stay word for word.

Each specialist also has its own page in the console, so you can use it directly without going through the chat.

| Agent | Reads | More detail |
|---|---|---|
| Insights Analyst | `data/marketing.db` (campaigns, posts, events, RSVPs, contacts, conversions) | [agency/insights/README.md](agency/insights/README.md) |
| Customer Researcher | `data/research/corpus.jsonl` and its embedding index | [agency/research/README.md](agency/research/README.md) |
| Content Studio | `data/brand/` (voice guide, platform and compliance rules, example posts), `data/events.json` | [agency/content/README.md](agency/content/README.md) |

Everything runs on Gemini through Vertex AI (`vertex_ai/gemini-3.5-flash-lite`), using the OpenAI Agents SDK with LiteLLM.

## Three things to try

Answers take roughly 10 to 60 seconds. The first request after the app has been idle can be slower while Cloud Run starts up.

### 1. Ask the data a question

1. Open the app and click **Insights** in the left sidebar.
2. Type `Which campaign brought the most repeat visits?` and click **Ask**.

You should see: **Saturday Run Club**, with **677** repeat visits, well ahead of Loyalty Launch (93) and Grand Opening Weekend (22). The SQL the analyst ran is shown under the answer.

### 2. Find out what customers are saying

1. Click **Research** in the sidebar.
2. Type `What do runners say about the Saturday Run Club?` and click **Ask**.

You should see a short summary and a few themes, each with a count of how many sources mention it and quotes you can click through to the original interview, survey answer or review. The biggest complaint is that the **pace is too fast** for newer runners. Other themes you should see include the **community** feel and praise for the run leaders, the **espresso** after the run (and the **wait** for it when the whole group arrives at once), and requests for **more run times**.

### 3. Have the team plan, write and hand you a post to approve

1. Click **Assistant** in the sidebar.
2. Send `Which event had the best attendance? Write an Instagram post celebrating it.`

You should see the plan first: an Insights step, then a Content Studio step that uses its result. The answer names the **Grand Opening Party on July 11** (DJ Crema), where **117 of 150** people who RSVP'd showed up, and comes with Instagram draft(s) that mention it. Each draft shows its brand-rule check and the critic's scores.

3. Click **Content Studio**. Type a name in the **Approver name** box at the top right, then click **Approve** on a draft.

You should see the draft locked and added to the posting calendar. Drafts that didn't pass the checks show **Approve anyway** instead, so a person always makes the final call.

You can also draft straight from the Content Studio page, for example `Draft three Instagram posts for this Saturday's run club`, which writes three posts for the December 12 run with Maya Chen.

## Concepts from class, and where they live

| Group | Concept | Where |
|---|---|---|
| Multi-Agent | Router pattern | `agency/router.py`: the planner returns a `RoutePlan`, code runs the steps, a combiner writes the reply |
| Multi-Agent | Generator/Critic | `agency/content/studio.py`, `generator.py`, `critic.py`: drafts are scored on the brand rubric and revised up to 3 times |
| Multi-Agent | Parallel fan-out | `agency/content/studio.py`: each draft goes through its own generate/critique loop in parallel |
| Text2SQL | Text2SQL | `agency/insights/agent.py`, `tools.py` (`list_tables`, `describe_table`, `run_sql`), schema notes in `data/marketing_mappings.json` from `build_mappings.py` |
| Text2SQL | Named entity matching | `agency/insights/tools.py` `find_entity`: "Twitter" -> `x`, "Bed Stuy" -> `Bedford-Stuyvesant`, flags ambiguous names |
| Text2SQL | Permissions on data access | `agency/insights/db.py`: read-only connection, a SQLite authorizer that allows only SELECT and blocks `contacts.email`, and a query timeout |
| RAG | Hybrid search | `agency/research/search.py`: BM25 (`bm25.py`) and vector search (`vertex.py`, gemini-embedding-001) fused with reciprocal rank fusion |
| RAG | Reranking | `agency/research/search.py` `_rerank`: an LLM rescores the top 30 fused results |
| Tools and Harnesses | Guardrails | `agency/insights/tools.py` `check_sql` (tool input guardrail on `run_sql`); `agency/content/rules.py` (hard brand and compliance checks on every draft) |
| Tools and Harnesses | Human-in-the-loop approval | `agency/content/approval.py` and `/approve` in `app.py`: nothing is scheduled until a named person approves it |
| Tools and Harnesses | Structured output | Pydantic output types throughout: `RoutePlan` and `HandOff` (`router.py`), `InsightsAnswer` (`insights/agent.py`), `agency/research/schema.py`, `agency/content/schema.py` |
| Evaluation | Offline eval suite | `evals/`: router cases, insights cases with SQL-backed number checks, research gold set (recall@5, MRR), content briefs |
| Evaluation | Model-as-a-judge with rubric | `evals/content_eval.py` (independent judge scores first vs final drafts), `evals/run_insights_evals.py` (judge checks) |
| Memory and Context | Memory across sessions, context trimming | `app.py` stores each conversation in a `SQLiteSession`; `agency/router.py` gives the planner only the last 12 messages |

## Evals

| Suite | Run it | Latest result |
|---|---|---|
| Router | `uv run evals/run_router_evals.py --repeat 3` | 50 cases with expected routes |
| Hand-offs | `uv run evals/check_handoff.py` | 8/8 |
| Insights Analyst | `uv run evals/run_insights_evals.py` | 40/40 cases, 72/72 checks, in two separate runs (Dec 8 and Dec 9); about 16 to 17k tokens and 5 to 7 seconds per question |
| Customer Researcher | `uv run evals/research_eval.py` | hybrid + rerank: recall@5 0.861, MRR 1.000 on 51 questions |
| Content Studio | `uv run evals/content_eval.py` | 46/50 drafts pass the loop; judge score 4.83 -> 4.89 first to final draft |

Result files and change logs are in `evals/results/`.

## Running it locally

You need [uv](https://docs.astral.sh/uv/) and a Google Cloud project with Vertex AI enabled.

```bash
gcloud auth application-default login
uv run app.py                  # then open http://localhost:8000
```

The database, its schema notes and the search index are committed. To rebuild them:

```bash
uv run scripts/generate_marketing_data.py     # data/marketing.db
uv run agency/insights/build_mappings.py      # data/marketing_mappings.json
uv run scripts/build_research_index.py        # data/research/index/
```

There's also a command line approach: `uv run -m agency "Which campaign brought the most repeat visits?"`

## Deployment

Cloud Run (europe-west1) builds and deploys from the `main` branch of this repo through a Cloud Build trigger, using Google's Python buildpack. `.python-version` pins Python 3.13, which the buildpack needs given our package versions and setup.
