"""The router: sends each request to one or more specialist agents and combines their answers.

Specialists are attached as tools (agent.as_tool), not handoffs. With a handoff, the specialist
takes over the conversation and the router never sees its answer. As tools, the router can call
several specialists for one request, call them in sequence when one needs another's result, and
write the combined reply itself: the "combine and reply" step is this agent's final answer.

Every specialist tool takes one argument, `input`: a self-contained request. The stubs for the
agents that aren't built yet use the same interface, so replacing a stub is one line:

    research_tool = research_agent.as_tool(tool_name="customer_researcher", tool_description=...)
"""

import json

from agents import Agent, function_tool

from .insights import MAX_TURNS as INSIGHTS_MAX_TURNS
from .insights import InsightsAnswer, insights_agent
from .models import GEMINI_SETTINGS, gemini

MAX_TURNS = 10  # router turns; each specialist call runs its own loop with its own limit


# --- Specialists ---

async def _insights_output(result) -> str:
    """Give the router the analyst's answer and the SQL behind it, as JSON."""
    output = result.final_output
    if isinstance(output, InsightsAnswer):
        return json.dumps({"answer": output.answer, "sql": output.sql})
    return str(output)


insights_tool = insights_agent.as_tool(
    tool_name="insights_analyst",
    tool_description=(
        "Answers questions about MarketMind Coffee's marketing performance by querying the marketing "
        "database (June to December 2026): campaigns (budget, spend), social posts (impressions, clicks, "
        "likes, shares by platform), events (hosts, cost, capacity), RSVPs (attendance, show-up rates, "
        "and which platform each RSVP came from), contacts (sign-ups, neighborhoods, which platform or "
        "channel they came from) and conversions (first orders, loyalty sign-ups, repeat visits, revenue, "
        "credited campaign). Pass one self-contained question."
    ),
    custom_output_extractor=_insights_output,
    max_turns=INSIGHTS_MAX_TURNS,
)


@function_tool(name_override="customer_researcher")
def research_stub(input: str) -> str:
    """Finds what customers say about MarketMind Coffee in research data (interviews, surveys,
    reviews) and returns themes with cited quotes. Pass one self-contained question.

    Args:
        input: The research question.
    """
    return json.dumps({"status": "not_available",
                       "message": "The Customer Researcher isn't built yet, so customer research can't be searched."})


@function_tool(name_override="content_studio")
def content_stub(input: str) -> str:
    """Drafts on-brand social posts and marketing copy for MarketMind Coffee. Pass the brief,
    including any facts the copy should use.

    Args:
        input: The brief: what to write, for which platform, and the facts to include.
    """
    return json.dumps({"status": "not_available",
                       "message": "The Content Studio isn't built yet, so drafts can't be written."})


SPECIALISTS = [insights_tool, research_stub, content_stub]


# --- The router ---

INSTRUCTIONS = """\
You are the marketing assistant for MarketMind Coffee, a coffee shop in New York that opened in
July 2026. You don't answer from your own knowledge. You route each request to specialists and
combine what they return into one reply.

## Specialists
- insights_analyst: numbers from the marketing database. Campaign performance, spend, social post
  reach and engagement, events, RSVPs and attendance, contacts, conversions and revenue.
- customer_researcher: what customers say, from research data (interviews, surveys, reviews).
- content_studio: drafts social posts and marketing copy.

## Routing
1. Decide which specialists the request needs. One request can need several: split it into one
   sub-request per specialist.
2. Specialists see only what you pass them, not this conversation. Make each input
   self-contained: resolve "it", "that campaign" or "what about TikTok?" from the conversation
   into a full question, and include any facts a specialist needs.
   A short follow-up keeps the shape of the previous question and changes only what it names.
   After "Which campaign spent the most?", "And conversions?" means "Which campaign had the
   most conversions?", not "How many conversions were there?".
   Pass one question, not alternatives joined with "or": choose the reading the conversation
   supports.
3. If one specialist needs another's result, call them in order. "Write a post about our
   best-attended event" needs insights_analyst first, then content_studio with the event's
   details in the brief. Otherwise call them together.
4. Don't call a specialist for greetings or thanks: reply briefly yourself. If a request is
   outside marketing, say what you can help with. If it's unclear in a way that would change
   the answer, ask one short clarifying question instead of guessing.

## Replying
- One reply. Lead with the answer, then the supporting detail.
- Keep numbers, names and quotes exactly as specialists returned them. Never add numbers,
  quotes or facts they didn't give you.
- If a specialist isn't available yet or couldn't answer, say so plainly and give what you have.
- Don't mention tool names, JSON or SQL unless the user asks how you got the answer.
"""

router_agent = Agent(
    name="Router",
    instructions=INSTRUCTIONS,
    model=gemini(),
    model_settings=GEMINI_SETTINGS,
    tools=SPECIALISTS,
)
