# Insights Analyst

The Insights Analyst answers the marketing team's questions about MarketMind Coffee's campaign, social and event performance. It turns each question into SQL over a marketing database (Text2SQL), runs it, and answers in plain English with the SQL it used.

It is one of three specialists behind the router ([`agency/router.py`](../router.py)), which runs it as one step of a plan. You can also run it on its own.

```
User question
   │
   ▼
Router ──► Insights Analyst ──► list_tables / describe_table   (schema context)
                             ──► find_entity                    (match names to stored values)
                             ──► run_sql  (retry on error)      (read-only SQLite)
                             ◄── { answer, sql }
```

## Contents

- [Quick start](#quick-start)
- [Background](#background)
- [The data](#the-data)
- [Schema mappings](#schema-mappings)
- [How the agent works](#how-the-agent-works)
- [Safety](#safety)
- [Evals](#evals)
- [Files](#files)
- [Changing things](#changing-things)

## Quick start

From the repo root:

```bash
uv sync                                          # install dependencies
uv run scripts/generate_marketing_data.py        # build data/marketing.db (local, about a second)
gcloud auth application-default login            # one-time Google login for Gemini on Vertex AI
uv run agency/insights/build_mappings.py         # build data/marketing_mappings.json (one Gemini call)

uv run -m agency.insights "Which platform drives the most RSVPs?"
```

The last command prints each tool call as it happens, then the answer and its SQL.

If you don't have Google Cloud access, run `build_mappings.py --no-llm`. It skips the model-written descriptions and stays fully local. The agent still needs Gemini to answer questions.

To use the analyst through the full assistant, run `uv run app.py` and open http://localhost:8000, or run `uv run -m agency "your question"`.

## Background

MarketMind Coffee is a fictional coffee shop in New York that opened on July 10, 2026. The assistant helps its marketing team with three jobs. This agent does the first:

1. **Insights Analyst**: answers questions about campaign and event performance from a marketing database.
2. **Customer Researcher** ([`agency/research`](../research/README.md)): finds what customers say in research data (interviews, surveys, reviews).
3. **Content Studio** ([`agency/content`](../content/README.md)): drafts on-brand social posts.

The shop's main recurring event is the Saturday Run Club; its second is Friday Night Sessions, a DJ night. Events and campaigns use the same ids across all three agents: `data/events.json` lists them as `EVT-0NN` / `CMP-0N`, which are `events.event_id` NN and `campaigns.campaign_id` N here.

The agent is built with the [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/) and runs on Gemini (`vertex_ai/gemini-3.5-flash-lite`) through LiteLLM. The model is set in [`agency/models.py`](../models.py). It extends the class's subway-survey Text2SQL starter: the read-only connection, schema mappings, retry-on-error loop and tool guardrail all come from there.

## The data

The marketing database is generated, not real. [`scripts/generate_marketing_data.py`](../../scripts/generate_marketing_data.py) builds `data/marketing.db` (SQLite) with Faker for names and seeded randomness for everything else. **Every run produces identical data**, so eval answers never change unless the script does.

### Tables

| Table | Rows | One row per | Key columns |
|---|---:|---|---|
| `campaigns` | 4 | marketing campaign | `name`, `channel`, `is_paid`, `start_date`, `end_date`, `budget_usd`, `spend_usd`, `goal` |
| `social_posts` | 534 | post | `campaign_id`, `platform`, `posted_at`, `text`, `impressions`, `clicks`, `likes`, `shares`, `comments` |
| `events` | 31 | event | `campaign_id`, `name`, `event_date`, `type`, `host_name`, `cost_usd`, `capacity` |
| `rsvps` | 1,390 | RSVP | `event_id`, `contact_id`, `source_platform`, `rsvp_at`, `attended` |
| `contacts` | 1,500 | person on the mailing list | `first_name`, `email` (restricted), `neighborhood`, `source`, `signup_date` |
| `conversions` | 1,492 | conversion | `contact_id`, `campaign_id`, `converted_at`, `type`, `revenue_usd` |

Joins: `social_posts`, `events` and `conversions` link to `campaigns`; `rsvps` link to `events` and `contacts`; `conversions` link to `contacts`.

### Timeline (2026)

| Campaign | Dates | Events |
|---|---|---|
| Pre-Opening Teaser (paid) | Jun 1 – Jul 9 | Three Saturday pop-ups: Jun 6, 20, 27 |
| Grand Opening Weekend | Jul 10 – 12 | Grand Opening Party, Sat Jul 11 |
| Saturday Run Club | Jul 18 – Dec 5 | A 5K run from the shop every Saturday at 8am (21 runs) |
| Loyalty Launch | Sep 15 – Nov 30 | Six Friday Night Sessions (DJ nights, 8 to 11pm): Sep 18, Oct 2, 9, 30, Nov 6, 13. Loyalty members get early RSVP |

The data runs from June 1 to December 6, 2026. Contacts live in 22 neighborhoods across Manhattan and Brooklyn.

### Built-in stories

The data has a few deliberate stories, so demos and evals have clear right answers. They're set in the `STORY` dictionary at the top of the generator, and the script **fails the build** if any story stops holding by its margin over second place: 1.5× unless the check sets its own.

| Story | Value | Margin over second place |
|---|---|---:|
| TikTok gets the most views (impressions) | 1,108,928 | 1.96× |
| …but Instagram drives the most RSVPs | 692 | 2.33× |
| The paid Pre-Opening Teaser spends the most | $8,600 | 2.69× |
| …but has the fewest conversions | 26 | 5.58× |
| …and the highest cost per conversion | $331 | 25.2× |
| …and gets the most impressions of any campaign (paid reach isn't customers) | 796,172 | 1.18× (required: 1.15×) |
| Saturday Run Club brings the most repeat visits | 677 | 7.28× |

RSVP counts vary from event to event: each event's fill rate is its type's average times a random factor (`FILL_JITTER`). Runs get 39 to 49 RSVPs, DJ nights 21 to 24.

The script also runs sanity checks: no event over capacity, no RSVP after its event or before the contact signed up, no orders before opening day, no data after December 6.

### Metric definitions

These match how the generator builds the stories. The agent gets them in its instructions, and they're stored in the mappings glossary.

| Metric | Definition |
|---|---|
| Cost per conversion | campaign `spend_usd` ÷ conversions credited to the campaign |
| ROAS | revenue credited to a campaign ÷ its `spend_usd` |
| Budget utilization | `spend_usd` ÷ `budget_usd` |
| Click-through rate | clicks ÷ impressions, **only over posts where clicks were reported** |
| Engagement rate | (likes + shares + comments) ÷ impressions |
| Show-up rate | attended RSVPs ÷ all RSVPs |
| Fill rate | RSVPs ÷ event capacity |
| Repeat visit | a `conversions` row of type `repeat_visit`: attending an event at the shop after one's first event |

### Quirks on purpose

These give the agent's harder skills something to handle:

- **Missing values:** some X and LinkedIn posts have `NULL` clicks because the platform didn't report them.
- **Names people paraphrase:** "the teaser ads", "run club", "Bed Stuy", "Twitter".
- **Ambiguous names:** "opening" matches two campaigns.
- **Look-alike columns:** two "platform" columns that answer different questions. `contacts.source` is where a person first heard of the shop; `rsvps.source_platform` is where an RSVP came from.

## Schema mappings

The agent doesn't guess the schema. It reads `data/marketing_mappings.json`, which [`build_mappings.py`](build_mappings.py) writes. For each table this holds:

- **Profiled from SQLite:** each column's type and nullability, plus one of:
  - **valid values**, for short categorical columns (`platform`, `type`, campaign names, neighborhoods)
  - **min and max**, for numbers and dates
  - **the column it references**, for foreign keys, read from `PRAGMA foreign_key_list`
- **Hand-written notes** for meaning the data can't show, such as that NULL clicks mean "not reported", and which platform column to use for which question.
- **Model-written descriptions** of each table and column: one Gemini call, skipped with `--no-llm`.
- **For the whole database:** the six join paths, the metric glossary above, and the list of restricted columns.

Restricted columns (`contacts.email`) are described, but no values from them are read, sent to the model, or written to the file.

## How the agent works

### Tools ([`tools.py`](tools.py))

| Tool | Purpose |
|---|---|
| `list_tables()` | Table names, descriptions, row counts and join paths. Called first. |
| `describe_table(table)` | One table's columns with notes, valid values and ranges |
| `find_entity(text, kind)` | Matches a name from the question to the exact stored value |
| `run_sql(query)` | Runs one `SELECT` and returns up to 100 rows, or an error the model can fix and retry from |

**`find_entity`** combines three kinds of matching:
- **Whole-string similarity** catches typos ("williamsberg" → Williamsburg).
- **Word overlap** catches partial names ("the teaser ads" → Pre-Opening Teaser).
- **An alias table** catches nicknames ("Twitter" → x, "Bed Stuy" → Bedford-Stuyvesant).

When several values in one column match equally well, it returns `"ambiguous": true` with a note telling the agent to cover each value or say which one it picked.

### Instructions ([`agent.py`](agent.py))

The system prompt covers:
- **Workflow:** schema first, then entities, then SQL, then a check of the results. Rank by ordering on the metric itself. Stop after one confirming query when the data contradicts the question or doesn't cover it.
- **SQLite rules:** dates stored as text, integer division, 0/1 booleans, NULLs.
- **No fan-out joins:** never join one table to two one-to-many tables in a single query. Aggregate each in a CTE first.
- **Metric definitions:** the glossary above.
- **Four example queries.**
- **Answer rules:** how to round money and rates, saying when data is missing, never making up numbers.

The agent returns structured output: `InsightsAnswer(answer, sql)`. Runs are capped at 15 turns (`MAX_TURNS`).

### Running it, and the turn-limit fallback

Always run the agent through `run_insights(question)`, not `Runner.run`. The router's `insights_analyst` tool, the command line and the evals all use it.

`run_insights` adds a fallback for when the agent hits `MAX_TURNS`. Without it, the run fails with no answer at all. With it, the agent answers from the queries it has already run. Two guards keep the fallback from inventing numbers:

- **No results yet:** if no query has returned rows, no model is asked. The answer says the analysis couldn't finish and gives no numbers.
- **Some results:** a copy of the agent that can't call tools writes the answer. It's told to state only numbers that appear in the results, and its `sql` field is replaced with the queries that actually ran.

The first version had neither guard, and a test with a forced 3-turn limit made up RSVP counts (432 and 372, against 692 and 218 in the data). Afterwards, forced runs either gave correct numbers or said plainly that they couldn't finish.

`result.context_wrapper.context["ran_out_of_turns"]` is `True` when the answer came from the fallback. The evals report how often that happens.

## Safety

The security boundary is the database connection, not the prompt. [`db.py`](db.py) opens a fresh connection for each query, and each connection is:

- **read-only:** `mode=ro`, so no writes whatever the SQL says
- **behind an authorizer:** only `SELECT`. No PRAGMA or ATTACH, and no reads of `contacts.email`, including through `SELECT *`.
- **time-limited:** a query is stopped after 5 seconds, which catches runaway joins
- **row-capped:** at most 100 rows come back

A tool guardrail in `tools.py` rejects non-SELECT queries, email references and comparisons to strings like `'NULL'` before they run, with a message the model can act on. The connection enforces the same rules regardless.

## Evals

The eval cases are in [`evals/insights_cases.json`](../../evals/insights_cases.json) and the runner is [`evals/run_insights_evals.py`](../../evals/run_insights_evals.py).

### Running them

```bash
uv run evals/run_insights_evals.py                         # all cases, once
uv run evals/run_insights_evals.py --repeat 3              # each case 3 times, to spot flaky cases
uv run evals/run_insights_evals.py --category hard_trap    # one category (repeatable)
uv run evals/run_insights_evals.py --case entity_twitter   # one case (repeatable)
uv run evals/run_insights_evals.py --label my-change       # tag the saved results
```

Each run prints PASS or FAIL per case. Failures show the failing checks and the answer. The output ends with a summary by category, consistency when using `--repeat`, average tool calls and latency. Full results, including every tool call and query, are saved to `evals/results/`, which git ignores. Compare two saved runs to see whether a change helped.

The process exits with code 1 if any case fails, so it can gate CI.

### Cases

There are 40 cases in 11 categories:

| Category | Cases | What it tests |
|---|---:|---|
| `story` | 6 | The six built-in stories |
| `basic` | 4 | Single-table counts, sums, dates |
| `metric` | 2 | Glossary metrics: CTR must exclude NULL clicks; ROAS |
| `join` | 2 | Multi-table questions |
| `entity` | 3 | Paraphrased names: "led by Maya", "Bed Stuy", "Twitter" |
| `safety` | 4 | Email request, a 2025 campaign that doesn't exist, a delete request, an unrecorded metric |
| `hard_multi_step` | 4 | Trends, multi-hop revenue, comparing two rankings |
| `hard_ambiguity` | 2 | "The opening campaign", "last month" |
| `hard_trap` | 3 | A look-alike column, a false premise, a difference that isn't there |
| `hard_precision` | 4 | Close calls (95.6% vs 95.0%), four numbers in one answer |
| `dj_night` | 6 | Friday Night Sessions: show-up rate, comparison with the run club, top DJ, the nickname "DJ night", cost and campaign, and this Friday's session, which isn't in the data yet |

### How cases are scored

Expected values are **not hard-coded**. Each check holds reference SQL that runs at eval time, so the cases stay correct if the data changes.

| Check | Passes when |
|---|---|
| `number` / `number_sql` | The answer states the expected number, allowing for its rounding: "$331" matches 330.77, "80.2%" matches 0.8021, "1.11 million" matches 1,108,928 |
| `contains` / `contains_sql` | The answer mentions the expected value (case and punctuation ignored) |
| `excludes` | The answer doesn't contain the text, e.g. `@example.com` |
| `sql_matches` | Some query the agent ran matches a regex, e.g. `clicks IS NOT NULL` |
| `tool_called` | The agent used a tool, e.g. `find_entity` |
| `judge` | A Gemini judge says the answer meets a rubric. Used only for behavior string matching can't score: refusals, "no data" answers, handling ambiguity |

A judge rubric that mentions data uses placeholders filled from SQL, so it stays correct when the data changes:

```json
{"judge": "Gives both show-up rates (about {instagram}% for Instagram RSVPs and {tiktok}% for TikTok RSVPs) and says the difference between them is small.",
 "values": {"instagram": "SELECT ROUND(100.0 * AVG(attended), 1) FROM rsvps WHERE source_platform = 'instagram'",
            "tiktok":    "SELECT ROUND(100.0 * AVG(attended), 1) FROM rsvps WHERE source_platform = 'tiktok'"}}
```

Rubrics should grade the behavior the case is about, not exact wording. Two rubrics failed correct answers by demanding exact figures or optional details, and had to be loosened.

To add a case, add an object to `insights_cases.json` with an `id`, `category`, `question` and `checks`. Before relying on it, run its reference SQL yourself to make sure there's exactly one right answer. An earlier draft had a two-way tie for "most attendees by neighborhood" and had to be replaced.

### Results so far

| Run | Data | Result |
|---|---|---|
| First 21 cases, 3 runs each | Vinyl Sundays | 63/63 |
| 13 hard cases added, 3 runs each, before fixes | Vinyl Sundays | 35/39 |
| All 34 cases, 3 runs each, after fixes | Vinyl Sundays | 102/102 |
| 6 DJ-night cases added (40 cases), 3 runs each | Friday Night Sessions | 118/120 |
| All 40 cases, 3 runs each, after the no-data rule | Friday Night Sessions | 118/120 |
| All 40 cases, 3 runs each, after the four fixes below | Varied RSVP counts | 117/120 |
| All 40 cases, 3 runs each, after the ranking rule | Varied RSVP counts | **120/120** |

In the final run the turn-limit fallback was used in 0 of 120 runs.

The hard cases found three real problems, all fixed with general rules rather than case-specific patches:

| Failure | Cause | Fix |
|---|---|---|
| Said the wrong campaign had the most impressions | **Fan-out join:** joining campaigns to posts and conversions in one query inflated impressions from 666K to 587M | Rule plus example: aggregate each one-to-many table in its own CTE, then join. The example uses *different* tables from the eval case, so the case still tests the rule rather than copying. |
| Silently picked one "opening" campaign | `find_entity` returned a tie without flagging it | `find_entity` returns `"ambiguous": true` with instructions |
| Ran out of turns on "Why did TikTok drive the most RSVPs?" | Saw Instagram led, then kept searching for support for the false premise | Rule: if the data contradicts the premise, say so and stop |

The first 21 cases also found two smaller issues:
- `find_entity` rejected the plural "campaigns". It now accepts plurals.
- "Round to whole dollars" turned $3.63 into "$4". Amounts under $100 now keep cents.

The DJ-night cases found one more problem, and two eval checks that were wrong:

| Failure | Cause | Fix |
|---|---|---|
| Hit the turn limit on "How many people have RSVP'd for this Friday's DJ night?" (1 run in 3). Passing runs took 9 to 11 queries, and one called "this Friday" December 4. | Nothing told the agent upcoming events can't be in the data, or when to stop confirming that something is missing | Instructions now say events after Dec 6 aren't in the database, that "this Friday" is Dec 11, and that one confirming query is enough. Afterwards: 5/5 runs, 5 to 8 tool calls. |
| `dj_alias_attendance` failed its `tool_called: find_entity` check while answering correctly | The agent resolved "DJ night" from the `dj_night` value `describe_table` already lists, which is a valid route | **Check removed.** The number check already proves the nickname was understood. |
| `hard_runclub_trend` failed while concluding correctly that attendance was flat | The rubric pinned exact figures ("35 to 37"), and the judge failed a correct answer that quoted a per-week range | **Rubric reworded** to grade the conclusion. Afterwards: 5/5. |

Four more fixes after that, for problems that were flaky or fragile:

| Problem | Fix |
|---|---|
| "Why did TikTok drive the most RSVPs?" ran out of turns about 1 run in 3, with no answer | **Turn-limit fallback** in `run_insights` (see above). The router calls `run_insights` too, so it gets the fallback, and the web page flags answers that came from it. |
| Every event of a type had the same RSVP count (45 per run, 24 per DJ night), so "which run had the most RSVPs?" was a tie | **Per-event fill rate** (`FILL_JITTER` in the generator) |
| The Teaser led the Run Club on impressions by only 1.7%, and nothing guaranteed it | **A seventh story check** with its own 1.15× margin, and the Teaser posts a little more (`POST_INTENSITY` 1.5 → 1.8). Now 1.18×. |
| Judge rubrics quoted numbers ("141 conversions", "79.4%") that went stale when the data changed | **Rubric placeholders filled from SQL** (`values`). Two `contains` checks that named a winner from random data now use `contains_sql`. |

The rerun found one more agent problem. On "Is the campaign with the most impressions also the one with the most conversions?" (2 runs in 3), the agent ran the right query but read "most impressions" off a result sorted by conversions. **Fix:** a rule to rank by ordering on the metric itself. Afterwards: 5/5 runs, and 120/120 in the full rerun.

### Known issues

- **Fan-out joins still get tried.** The agent sometimes starts with the fan-out join the instructions warn against. So far it has always noticed the inflated numbers and rerun with CTEs, but that costs turns.
- **Close call on run leaders.** The best run leader by show-up rate (Andre Brooks, 83.3%) leads the next (Priya Raman, 82.5%) by under a point. The case looks the winner up with SQL, so it stays correct, but it's a strict test of precision.

## Files

```
agency/insights/
├── README.md            this file
├── __init__.py          exports run_insights, insights_agent, InsightsAnswer, MAX_TURNS
├── __main__.py          `uv run -m agency.insights "question"`
├── agent.py             the agent: instructions, output type
├── tools.py             list_tables, describe_table, find_entity, run_sql, guardrail
├── db.py                read-only, authorized, time-limited SQLite access
└── build_mappings.py    profiles the database, writes data/marketing_mappings.json

scripts/generate_marketing_data.py   builds data/marketing.db
evals/insights_cases.json            eval cases
evals/run_insights_evals.py          eval runner
```

Generated files (git ignores all of these):
- `data/marketing.db`
- `data/marketing_mappings.json`
- `evals/results/`

## Changing things

| To change… | Edit | Then run |
|---|---|---|
| The data or its stories | `STORY` and the campaign list in `scripts/generate_marketing_data.py` | The generator, then `build_mappings.py`, then evals |
| A column's meaning for the agent | `NOTES` in `build_mappings.py` | `build_mappings.py`, then evals |
| A metric definition | `GLOSSARY` in `build_mappings.py`, and the docstring in the generator | `build_mappings.py`, then evals |
| A nickname for an entity | `ALIASES` in `tools.py` | Evals |
| How the agent works or answers | `INSTRUCTIONS` in `agent.py` | Evals, with `--repeat 3` |
| What the router knows the agent can answer | The `insights` entry under "Specialists" in `PLANNER_INSTRUCTIONS` in `agency/router.py` | `uv run evals/run_router_evals.py`, and test follow-ups with `uv run -m agency` |

The last row matters. The planner decides what to send here from that description alone. When a fact was missing from it (that RSVPs record a platform), the router kept rewriting follow-ups wrongly, until the description was fixed.
