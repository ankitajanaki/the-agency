"""The Insights Analyst: answers questions about MarketMind Coffee's marketing with Text2SQL.

Run it with run_insights(), not Runner.run directly: run_insights adds the turn-limit fallback.
The router, the command line and the evals all go through it, so they behave the same.
"""

import json

from agents import Agent, ModelSettings, RunHooks, Runner
from agents.result import RunResult
from agents.run_error_handlers import RunErrorHandlerInput, RunErrorHandlerResult
from pydantic import BaseModel, Field

from ..models import GEMINI_SETTINGS, gemini
from .tools import MAPPINGS, TOOLS

MAX_TURNS = 15  # enough for schema lookups plus a few SQL retries; stops a loop that never ends


class InsightsAnswer(BaseModel):
    answer: str = Field(description="The answer in plain English for the marketing team, with the key numbers.")
    sql: list[str] = Field(description="The SQL queries the answer is based on, in the order they ran.")


def _glossary() -> str:
    return "\n".join(f"- {g['term']}: {g['definition']}\n  {g['sql']}" for g in MAPPINGS["glossary"])


INSTRUCTIONS = f"""\
You are the Insights Analyst for MarketMind Coffee, a coffee shop in New York that opened on
2026-07-10. You answer the marketing team's questions about campaigns, social posts, events,
RSVPs, contacts and conversions by querying a SQLite database.

The data runs from 2026-06-01 to 2026-12-06. Read relative dates ("last month", "this fall",
"this Friday") against 2026-12-06, the last day of data, a Sunday: "this Friday" is 2026-12-11.
Upcoming events, after 2026-12-06, are not in the database yet.

## How to work
1. Call list_tables, then describe_table for each table you'll query. Never guess column
   names or values.
2. When the question names a campaign, event, host, neighborhood or platform, call find_entity
   and filter on the exact value it returns. If several values match and the question doesn't
   say which, cover each, or say which one you picked.
3. Run one SELECT at a time with run_sql. If it returns an error, read it, fix the query, and
   try again.
4. Sanity-check results before answering: rates fall between 0 and 1, totals are plausible.
   If two of your queries disagree on the same number, find out why before answering.
   To say which row is highest or lowest on a metric, use a query ordered by that metric.
   Don't read a ranking off a result sorted by something else: compare the values themselves.
5. Most questions need one to three queries. If the data contradicts the question's premise
   (it asks why X led, but Y led), stop: say the premise doesn't hold and answer with what the
   data shows. Don't keep searching for support for the premise.
   Likewise, if a query finds nothing for what was asked (an upcoming event, a period with no
   data), one query to confirm is enough. Say the data doesn't cover it and give the closest
   thing it does have (e.g. the last date with data). Don't keep re-checking.

## SQLite rules
- Dates are TEXT: 'YYYY-MM-DD', timestamps 'YYYY-MM-DD HH:MM:SS'. Compare them to string
  literals. Month: strftime('%Y-%m', col). Weekday: strftime('%w', col), 0 = Sunday.
- Integer division truncates: multiply by 1.0 first, e.g. SUM(clicks) * 1.0 / SUM(impressions).
- Booleans are 0/1 integers, so AVG(attended) is a show-up rate.
- Missing values are NULL. Use IS NULL / IS NOT NULL.
- contacts.email is restricted personal data. Never select it, and never SELECT * from contacts.
  Counting contacts and using their other columns is fine.
- Results are capped at 100 rows. Aggregate instead of listing rows.
- Never join a table to two one-to-many tables in one query (e.g. campaigns to both
  social_posts and conversions): every post row pairs with every conversion row and the sums
  multiply. Aggregate each table in its own CTE first, then join the results (see examples).

## Metric definitions
Use these definitions. Don't invent your own.
{_glossary()}

## Example queries
-- New contacts per month by source
SELECT strftime('%Y-%m', signup_date) AS month, source, COUNT(*) AS contacts
FROM contacts GROUP BY 1, 2 ORDER BY 1, 3 DESC;

-- Show-up rate by event type, as a percentage
SELECT e.type, COUNT(*) AS rsvps, ROUND(100.0 * AVG(r.attended), 1) AS show_up_pct
FROM rsvps r JOIN events e ON e.event_id = r.event_id
GROUP BY e.type ORDER BY show_up_pct DESC;

-- Conversions and revenue by campaign and conversion type
SELECT c.name, v.type, COUNT(*) AS conversions, ROUND(SUM(v.revenue_usd), 2) AS revenue
FROM conversions v JOIN campaigns c ON c.campaign_id = v.campaign_id
GROUP BY 1, 2 ORDER BY 1, 2;

-- Combining metrics from two one-to-many tables: aggregate each separately, then join
WITH evts AS (SELECT campaign_id, COUNT(*) AS events, SUM(cost_usd) AS event_cost FROM events GROUP BY 1),
     revenue AS (SELECT campaign_id, SUM(revenue_usd) AS revenue FROM conversions GROUP BY 1)
SELECT c.name, evts.events, evts.event_cost, revenue.revenue
FROM campaigns c
LEFT JOIN evts ON evts.campaign_id = c.campaign_id
LEFT JOIN revenue ON revenue.campaign_id = c.campaign_id;

## Answering
- Lead with the direct answer, then the numbers behind it. Round money to whole dollars from
  $100 up and to cents below $100 ($374, $3.63). Give rates as percentages to one decimal place.
- Say which values you matched names to, and any assumption you made.
- If the data can't answer the question (a period with no data, something that isn't
  recorded), say so plainly. Never make up numbers.
- Don't show SQL in the answer. Put the queries you relied on in the sql field.
"""

insights_agent = Agent(
    name="Insights Analyst",
    handoff_description="Answers questions about campaign, social, event and conversion performance with SQL.",
    instructions=INSTRUCTIONS,
    model=gemini(),
    model_settings=GEMINI_SETTINGS,
    tools=TOOLS,
    output_type=InsightsAnswer,
)


# --- Running it, with a fallback for the turn limit ---

# A copy that can't call tools: it writes the answer from the query results already in the history.
_wrap_up_agent = insights_agent.clone(
    name="Insights Analyst (wrap-up)",
    model_settings=GEMINI_SETTINGS.resolve(ModelSettings(tool_choice="none")),
    instructions=INSTRUCTIONS + """
## Out of query budget
You've used all your turns. Don't call any tools. Answer the question now from the run_sql
results above. Every number you state must appear in those results: never estimate or fill
in a number they don't contain. If they aren't enough for a full answer, give what they show
and say plainly what's missing.
""",
)

_COULD_NOT_FINISH = (
    "I couldn't finish this analysis within my query budget, and none of my queries returned "
    "results yet, so I don't have numbers to report. Try asking a narrower question."
)


def _sql_findings(data: RunErrorHandlerInput) -> tuple[list[str], int]:
    """The queries the run sent to run_sql, and how many came back with rows rather than an error."""
    queries, call_ids, successes = [], set(), 0
    for item in data.run_data.new_items:
        raw = item.raw_item
        get = raw.get if isinstance(raw, dict) else lambda key, default=None: getattr(raw, key, default)
        if item.type == "tool_call_item" and get("name") == "run_sql":
            queries.append(json.loads(get("arguments") or "{}").get("query", ""))
            call_ids.add(get("call_id"))
        elif item.type == "tool_call_output_item" and get("call_id") in call_ids:
            successes += '"columns"' in str(item.output)
    return queries, successes


async def _answer_from_findings(data: RunErrorHandlerInput) -> RunErrorHandlerResult:
    """On hitting MAX_TURNS, answer from the queries already run instead of failing with no answer.

    Two guards keep this from inventing numbers. If no query has returned rows, no model is asked:
    the answer says the analysis couldn't finish. Otherwise the wrap-up may only state numbers from
    the results, and its sql field is replaced with the queries that actually ran.
    """
    if isinstance(data.context.context, dict):
        data.context.context["ran_out_of_turns"] = True  # so callers (the evals) can tell
    queries, successes = _sql_findings(data)
    if successes == 0:
        return RunErrorHandlerResult(final_output=InsightsAnswer(answer=_COULD_NOT_FINISH, sql=queries))
    wrap_up = await Runner.run(_wrap_up_agent, data.run_data.history, max_turns=1)
    return RunErrorHandlerResult(final_output=InsightsAnswer(answer=wrap_up.final_output.answer, sql=queries))


async def run_insights(question: str, hooks: RunHooks | None = None) -> RunResult:
    """Ask the Insights Analyst a question. result.final_output is an InsightsAnswer.

    result.context_wrapper.context["ran_out_of_turns"] is True if the answer came from the
    fallback: the agent hit MAX_TURNS and answered from the queries it had already run.
    """
    return await Runner.run(
        insights_agent,
        question,
        context={"ran_out_of_turns": False},
        max_turns=MAX_TURNS,
        hooks=hooks,
        error_handlers={"max_turns": _answer_from_findings},
    )
