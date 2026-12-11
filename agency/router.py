"""The router: plan, run, combine.

Each user message goes through three steps:

1. Plan. The planner agent (no tools, structured output) reads the message and the conversation so
   far and returns a RoutePlan: the route (insights, research, content, multi or out_of_scope), the
   reason, and one step per specialist with a self-contained sub-question.
2. Run. Plain Python runs the steps in order. When a step uses earlier results, they are passed
   forward: the Customer Researcher's themes and quotes go to the Content Studio as structured
   research, and an earlier answer is written into the next step's sub-question by a small
   hand-off agent ("our best-attended event" becomes "the Halloween Run on Oct 31, 47 attendees").
3. Combine. The combiner agent writes one short reply (a one-line answer and at most 3 bullets)
   from the specialists' results. The page shows the full results in cards above it, so the reply
   summarizes rather than repeats them. For out_of_scope it gets no results and replies briefly.

The specialists keep their own loops and limits: the Insights Analyst (agency/insights), the
Customer Researcher (agency/research) and the Content Studio (agency/content).

This is orchestration in code, not by the LLM: the planner decides which agents to use, but code
decides the order and the hand-offs, so they can be tested on their own (evals/run_router_evals.py).
"""

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Literal

from agents import Agent, Runner, SQLiteSession, trace
from pydantic import BaseModel, Field

from .content.details import NeedsDetails
from .content.studio import create_posts
from .insights import InsightsAnswer, run_insights
from .models import GEMINI_SETTINGS, gemini
from .research import research

Route = Literal["insights", "research", "content", "multi", "out_of_scope"]
AgentName = Literal["insights", "research", "content"]

AGENT_LABELS = {"insights": "Insights Analyst", "research": "Customer Researcher", "content": "Content Studio"}
HISTORY_ITEMS = 12  # how many earlier messages (user and assistant) the planner sees
MAX_KEY_FACTS = 3  # facts handed to a later step; the headline numbers, not a whole breakdown


# --- 1. Plan ---

class Step(BaseModel):
    agent: AgentName
    sub_question: str = Field(description="A self-contained question or request for this agent")
    uses_results_from: list[int] = Field(
        default_factory=list,
        description="Numbers of earlier steps (1 = the first step) whose results this step needs",
    )


class RoutePlan(BaseModel):
    route: Route
    reason: str = Field(description="One sentence: why this route")
    steps: list[Step] = Field(default_factory=list, description="Empty for out_of_scope")


PLANNER_INSTRUCTIONS = """\
You plan requests for the marketing assistant of MarketMind Coffee, a coffee shop in New York
that opened in July 2026. Its main event is the Saturday Run Club, a 5K from the shop every
Saturday at 8am. Its second is Friday Night Sessions, a DJ night from 8 to 11pm that loyalty
members get early RSVP to. Today is 2026-12-08. This week's upcoming events are Friday Night
Sessions on Fri Dec 11 with DJ Static Bloom and the Saturday Run Club on Sat Dec 12 with Maya
Chen. They are scheduled but not in the marketing database (its data ends 2026-12-06).

You don't answer requests. You decide which specialists handle each one and what to ask them.

## Specialists
- insights: numbers from the marketing database. Campaigns (budget, spend), social posts
  (impressions, clicks, likes, shares by platform), events (hosts, cost, capacity), RSVPs
  (attendance, show-up rates, the platform each RSVP came from), contacts (sign-ups,
  neighborhoods, source) and conversions (first orders, loyalty sign-ups, repeat visits, revenue).
  Anything counted, summed, ranked or compared.
- research: what customers say, from interviews, post-event surveys and reviews. Opinions,
  reasons, complaints, what people liked, why they come back.
- content: drafts social posts and marketing copy for MarketMind Coffee (Instagram, TikTok, X,
  LinkedIn), including rewriting a post.

## Routes
- insights, research or content: the request needs exactly one specialist.
- multi: the request needs two or more different specialists.
- out_of_scope: greetings, thanks, and anything that isn't MarketMind Coffee's marketing (general
  knowledge, other businesses, personal tasks, coding). Use no steps.

## Steps
1. Use only the specialists the request asks for. A post about the run club, or thanking people
   who came to an event, is content alone: add insights or research only when the user asks for
   numbers or for what customers said. One step per specialist, in the order they should run.
2. Specialists see only the sub-question, not this conversation. Make each one self-contained:
   resolve "it", "that night" or "what about TikTok?" from the conversation, and include facts
   from the conversation the specialist needs. A short follow-up keeps the shape of the previous
   question and changes only what it names: after "Which campaign spent the most?", "And
   conversions?" means "Which campaign had the most conversions?".
   For content, copy every date, time, place and host the user gave word for word, and never add
   one they didn't give. When your last reply asked for an event's date, time or place, the user's
   answer completes that request: route it to content with the original request plus the answer.
3. If a step needs an earlier step's result, put it after that step and list the earlier step's
   number in uses_results_from. Write the sub-question as if the result were known ("Write an
   Instagram post celebrating our best-attended event"): it will be filled in before the step runs.
   - "Write a post about our best-attended event": insights, then content using step 1.
   - "Write posts for Saturday's run that reflect what runners told us": research, then content
     using step 1.
   - "How did the DJ nights do, and what did guests think?": insights and research, neither
     using the other.
4. If the conversation already has the facts a step needs, put them in the sub-question instead
   of asking another specialist again.
5. Never ask insights about the upcoming events above: they aren't in the database. Content can
   write about them directly.
6. Ask one question per step, not alternatives joined with "or".
"""

planner_agent = Agent(
    name="Planner",
    instructions=PLANNER_INSTRUCTIONS,
    model=gemini(),
    model_settings=GEMINI_SETTINGS,
    output_type=RoutePlan,
)


# The planner sometimes refers to earlier results by the router's own machinery: "from step 1",
# "{result_1}", "[result of step 1]", "from the insights data". Specialists don't know about each
# other, so these must be replaced with the results themselves before a step runs.
STEP_REFERENCE = re.compile(r"\b(?:step|result)[ _]?(\d+)\b", re.I)
PIPELINE_MENTION = re.compile(
    r"\{[^}]*\}|\[[^\]]*\]|\b(?:step|result)[ _]?\d+\b|\binsights (?:data|analyst|specialist)\b|"
    r"\bspecialists?\b|\bcontent studio\b|\bcustomer researcher\b|\bresearch (?:results|output)\b",
    re.I,
)


def tidy_plan(plan: RoutePlan) -> RoutePlan:
    """Make the plan consistent before it runs:
    - A sub-question that mentions an earlier step ("step 1", "{result_1}") uses that step's
      results; one with any other placeholder uses every earlier step. The hand-off agent then
      replaces the mention with the results.
    - References to steps that don't come earlier are dropped.
    - The route is set from the steps: two or more different agents is multi, none is out_of_scope."""
    steps = []
    for i, s in enumerate(plan.steps, start=1):
        uses = set(s.uses_results_from) | {int(n) for n in STEP_REFERENCE.findall(s.sub_question)}
        if not uses and PIPELINE_MENTION.search(s.sub_question):
            uses = set(range(1, i))
        steps.append(s.model_copy(update={"uses_results_from": sorted(n for n in uses if 1 <= n < i)}))
    agents = {s.agent for s in steps}
    route = "out_of_scope" if not agents else "multi" if len(agents) > 1 else next(iter(agents))
    return plan.model_copy(update={"route": route, "steps": steps})


async def plan_request(message: str, history: list[dict] | None = None) -> RoutePlan:
    """Step 1: the planner's raw plan (the router evals score this)."""
    result = await Runner.run(planner_agent, [*(history or []), {"role": "user", "content": message}], max_turns=2)
    return result.final_output


# --- 2. Run ---

@dataclass
class StepResult:
    step: int
    agent: str
    sub_question: str  # as run, after earlier results were filled in
    output: str  # what the combiner reads: the specialist's answer as JSON
    ok: bool = True
    data: object = field(default=None, repr=False)  # the specialist's own response object
    key_facts: list[str] = field(default_factory=list)  # facts handed forward from earlier steps
    asks: str = ""  # a question the user has to answer before this step can run


class HandOff(BaseModel):
    sub_question: str = Field(description="The rewritten, self-contained sub-question")
    key_facts: list[str] = Field(
        default_factory=list,
        description="Short facts from the earlier results that the next step must use, each with its number or name",
    )


HANDOFF_INSTRUCTIONS = """\
You pass results between specialists. Return two things.

sub_question: the next step's sub-question, rewritten so it stands on its own. Replace references
to earlier results ("our best-attended event", "that campaign", "those numbers", "step 1") and
placeholders ("{result_1}", "[result of step 1]") with the specific names, dates and numbers from
the earlier results. No placeholder may be left. Drop any mention of where they came from ("from
the insights data", "from step 1", "per the research"): the next specialist doesn't know about the
others. Keep the rest of the sub-question as it is, and add only facts the earlier results state.

key_facts: the facts from the earlier results that the next step needs, each one short and
specific, with its number or name exactly as the results give it. Each fact must say what its
number counts, and related numbers stay together in one fact so neither can be misread: "117
people came, out of 150 who RSVP'd", not "117 attendees" and "150 RSVPs" as separate facts. Only facts that serve the sub-question: for a post celebrating the best-attended event,
the event, its date and its attendance, not every other number. Give at most 3 key_facts, the
headline totals first. Never one fact per row of a breakdown (each week, each date): a single
social post can't carry them all. Take key_facts only from
database results (numbers, names, dates), never from customer research: its themes and quotes are
passed on separately. In the sub-question, name research themes in a few words.
"""

handoff_agent = Agent(
    name="Hand-off writer",
    instructions=HANDOFF_INSTRUCTIONS,
    model=gemini(),
    model_settings=GEMINI_SETTINGS,
    output_type=HandOff,
)


async def _fill_in(sub_question: str, earlier: list[StepResult]) -> HandOff:
    """Write earlier results into a sub-question and pick out the facts the next step needs. If the
    rewrite still mentions the pipeline ("step 1", "{result_1}"), ask once more, naming what is left."""
    context = "\n\n".join(f"Step {r.step} ({AGENT_LABELS[r.agent]}):\n{_brief(r)}" for r in earlier)
    prompt = f"Earlier results:\n{context}\n\nNext step's sub-question:\n{sub_question}"
    handoff = (await Runner.run(handoff_agent, prompt, max_turns=1)).final_output
    left = PIPELINE_MENTION.findall(handoff.sub_question)
    if left:
        retry = (f"{prompt}\n\nYour rewrite was:\n{handoff.sub_question}\n\nIt still contains "
                 f"{', '.join(map(repr, left))}. Replace each with the specific facts from the earlier "
                 "results, or remove it.")
        handoff = (await Runner.run(handoff_agent, retry, max_turns=1)).final_output
    if not handoff.sub_question.strip():
        handoff = handoff.model_copy(update={"sub_question": sub_question})
    # Key facts come from database results only; research travels as themes and quotes. Keep a fact
    # only if its words come more from the database results than from the research.
    database = _words(" ".join(_brief(r) for r in earlier if r.agent != "research"))
    research_ = _words(" ".join(_brief(r) for r in earlier if r.agent == "research"))
    kept = []
    for fact in handoff.key_facts:
        words = _words(fact)
        if words and len(words & database) > 0 and len(words & database) >= len(words & research_):
            kept.append(fact)
    # The Content Studio flags any key point a draft leaves out, so a long list sinks every draft.
    return handoff.model_copy(update={"key_facts": kept[:MAX_KEY_FACTS]})


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9.,%$'-]*", text.lower().replace(",", "")) if len(w) > 2 or w.isdigit()}


def _brief(r: StepResult) -> str:
    """The part of a result the hand-off agent sees: the answer, not the SQL or source snippets.
    For research, only the themes and their summaries: without the quotes it can't copy (and
    garble) them. The quotes reach the Content Studio separately, word for word."""
    themes = getattr(r.data, "themes", None)
    if r.agent == "research" and themes:
        return "Customer research themes:\n" + "\n".join(f"- {t.theme}: {t.summary}" for t in themes)
    return getattr(r.data, "answer", None) or r.output


async def _run_insights(question: str):
    result = await run_insights(question)
    output = result.final_output
    if isinstance(output, InsightsAnswer):
        # ran_out_of_turns: the answer came from the turn-limit fallback (the web page flags it).
        ran_out = bool((result.context_wrapper.context or {}).get("ran_out_of_turns"))
        return output, json.dumps({"answer": output.answer, "sql": output.sql, "ran_out_of_turns": ran_out})
    return None, str(output)


async def _run_research(question: str):
    r = await asyncio.to_thread(research, question)  # blocking model calls: keep them off the event loop
    return r, r.model_dump_json()


async def _run_content(request: str, research_results: list, key_facts: list[str]):
    # Themes go over as structured data, quotes and doc ids intact, not copied by a model. Facts
    # from earlier steps become key points, which the studio must carry, not just background in
    # the request.
    themes = [t for r in research_results for t in r.themes] or None
    r = await asyncio.to_thread(create_posts, request, research=themes, key_points=key_facts or None)
    return r, r.model_dump_json(exclude={"drafts": {"__all__": {"history"}}})


async def run_plan(plan: RoutePlan, on_step=None) -> list[StepResult]:
    """Step 2: run the steps in order, passing earlier results forward. on_step(result) is called
    after each step (the command line uses it to print progress)."""
    results: list[StepResult] = []
    for i, step in enumerate(plan.steps, start=1):
        # The Content Studio always gets earlier research; other steps get what they asked for.
        uses = set(step.uses_results_from)
        if step.agent == "content":
            uses |= {r.step for r in results if r.agent == "research"}
        earlier = [r for r in results if r.step in uses and r.ok]
        question, key_facts = step.sub_question, []
        # A step that needs an earlier step's answer can't run without it: its sub-question still
        # says "our best-attended event" or "{result_1}". Report it as skipped instead.
        failed = [n for n in step.uses_results_from if any(r.step == n and not r.ok for r in results)]
        if failed:
            message = (f"The {AGENT_LABELS[step.agent]} step was skipped: it needs step "
                       f"{', '.join(map(str, failed))}, which failed.")
            result = StepResult(i, step.agent, question, json.dumps({"status": "error", "message": message}), ok=False)
            results.append(result)
            if on_step:
                on_step(result)
            continue
        try:
            # Earlier answers are written into the sub-question, and their key facts picked out.
            # Research also reaches the studio as structured themes, quotes included (below).
            if earlier:
                handoff = await _fill_in(question, earlier)
                question, key_facts = handoff.sub_question, handoff.key_facts
            if step.agent == "insights":
                data, output = await _run_insights(question)
            elif step.agent == "research":
                data, output = await _run_research(question)
            else:
                data, output = await _run_content(question, [r.data for r in earlier if r.agent == "research"],
                                                  key_facts)
            result = StepResult(i, step.agent, question, output, data=data, key_facts=key_facts)
        except NeedsDetails as e:  # an event post with no date, time or place: ask the user
            result = StepResult(i, step.agent, question, json.dumps({"status": "needs_details", "answer": e.question}),
                                key_facts=key_facts, asks=e.question)
        except Exception as e:  # missing index, credentials, model errors: report it, keep going
            message = f"The {AGENT_LABELS[step.agent]} failed: {type(e).__name__}: {str(e)[:300]}"
            result = StepResult(i, step.agent, question, json.dumps({"status": "error", "message": message}), ok=False)
        results.append(result)
        if on_step:
            on_step(result)
    return results


# --- 3. Combine ---

COMBINER_INSTRUCTIONS = """\
You are the marketing assistant for MarketMind Coffee, a coffee shop in New York. You get the
user's message and what each part of the team found. Write one short reply that a busy shop owner
can read in ten seconds. The full results (numbers, quotes, drafts) are shown in cards right above
your reply, so summarize them; don't repeat them.

## When the route is out_of_scope
There are no results. For a greeting or thanks, reply in one warm sentence. Otherwise say in one
sentence that it's outside what you help with, without answering it, and that you can help with
marketing numbers (campaigns, posts, events, RSVPs, conversions), what customers say, and drafting
social posts.

## Format
- First line: the answer in one plain sentence, with the key number or name in **bold**.
- Then at most 3 bullets, one short line each, only for what the first line doesn't already say.
  For a message with several parts, one bullet per part.
- Under 80 words in all. Plain everyday words. No headings, tables, greetings, "Here's" openers
  or closing recap.

## Rules
- Keep numbers and names exactly as given. Never add numbers, quotes or facts that aren't there.
- Customer research: name the main themes in a few words each. Quote at most one short line,
  word for word, with its document id in brackets.
- Drafts: don't copy their text. Say how many there are and for which platform, flag any marked
  needs_review, and end with "They need your approval before posting."
- If a result's status is "needs_details", no drafts were written: don't write any, and don't
  ask the question (it is added after your reply).
- If something failed, say in one sentence which part couldn't be done, then give the rest.
- Never mention agents, specialists, steps, JSON or SQL unless the user asks how you got it.
"""

combiner_agent = Agent(
    name="Combiner",
    instructions=COMBINER_INSTRUCTIONS,
    model=gemini(),
    model_settings=GEMINI_SETTINGS,
)


def _for_combiner(r: StepResult) -> str:
    """The part of a result the combiner needs to summarize it: the answer, the research themes
    with one quote each, and each draft's platform and status. Not the SQL, source snippets, draft
    text or rubric scores: the page shows those in the step cards, and with them in front of it the
    combiner tends to repeat them."""
    data = r.data
    if not r.ok or data is None:
        return r.output  # errors and needs_details, as JSON
    if r.agent == "research":
        lines = [f"Answer: {data.answer}"]
        for t in getattr(data, "themes", []):
            quote = f' Quote: "{t.quotes[0].quote}" ({t.quotes[0].doc_id})' if t.quotes else ""
            lines.append(f"- Theme: {t.theme} ({t.mentions} sources). {t.summary}{quote}")
        return "\n".join(lines)
    if r.agent == "content":
        platform = getattr(getattr(data, "brief", None), "platform", "")
        # The studio's answer repeats every draft with its scores; its first line is the summary.
        lines = [f"Answer: {data.answer.splitlines()[0] if data.answer else ''}", f"{len(data.drafts)} {platform} drafts:"]
        lines += [f"- Draft {d.draft_id} ({d.angle}): {d.status}" for d in data.drafts]
        return "\n".join(lines)
    return getattr(data, "answer", None) or r.output


async def combine(message: str, plan: RoutePlan, results: list[StepResult]) -> str:
    """Step 3: one short reply from all the results."""
    parts = [f"User's message:\n{message}", f"Route: {plan.route}"]
    for r in results:
        parts.append(f"{AGENT_LABELS[r.agent]} was asked: {r.sub_question}\nFound:\n{_for_combiner(r)}")
    return (await Runner.run(combiner_agent, "\n\n".join(parts), max_turns=1)).final_output


def _drafts_for_history(results: list[StepResult]) -> str:
    """The drafts' text, for the conversation history only: the reply no longer repeats it, but a
    follow-up like "make draft 2 shorter" needs the planner to see it."""
    lines = [f"Draft {d.draft_id}: {d.text}" for r in results if r.agent == "content" and r.ok
             for d in getattr(r.data, "drafts", None) or []]
    return "Drafts written:\n" + "\n".join(lines) if lines else ""


# --- The whole turn ---

@dataclass
class Turn:
    reply: str
    plan: RoutePlan
    results: list[StepResult]


def _history(items: list[dict]) -> list[dict]:
    """Earlier user and assistant messages from a session, as plain text messages."""
    out = []
    for item in items:
        if item.get("role") not in ("user", "assistant"):
            continue  # tool calls and results from older sessions
        content = item.get("content")
        if isinstance(content, list):  # an SDK output message: [{"type": "output_text", "text": ...}]
            content = "".join(c.get("text", "") for c in content if isinstance(c, dict))
        if content:
            out.append({"role": item["role"], "content": content})
    return out[-HISTORY_ITEMS:]


async def handle(message: str, session: SQLiteSession | None = None, on_plan=None, on_step=None) -> Turn:
    """Plan, run and combine one message. With a session, the planner sees the conversation and
    the turn is saved to it. on_plan(plan) and on_step(result) report progress."""
    history = _history(await session.get_items()) if session else []
    with trace("MarketMind router"):
        plan = tidy_plan(await plan_request(message, history))
        if on_plan:
            on_plan(plan)
        results = await run_plan(plan, on_step=on_step)
        asks = [r.asks for r in results if r.asks]
        # A question on its own goes to the user as it is; otherwise the combiner works it in.
        reply = asks[0] if asks and len(results) == 1 else await combine(message, plan, results)
        if asks and asks[0] not in reply:
            reply = f"{reply}\n\n{asks[0]}"
    if session:
        saved = "\n\n".join(p for p in (reply, _drafts_for_history(results)) if p)
        await session.add_items([{"role": "user", "content": message}, {"role": "assistant", "content": saved}])
    return Turn(reply, plan, results)
